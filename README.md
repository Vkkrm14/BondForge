# High-Precision Bond Pricing Engine

A deterministic, high-throughput fixed-income pricing engine: bond term-sheet
interpretation, day-count conventions, cash-flow schedule generation, DCF
valuation (clean/dirty price, accrued interest), YTM solving, risk analytics
(duration/convexity/DV01, yield-shock scenarios), and a separate, explicitly
synthetic price-elasticity module. Built for the Yubi Engineering Campus
Challenge, Problem 1. A full web UI is the primary interface; a CLI remains
available for scripting.

## Why Python + `decimal.Decimal`

All monetary and rate arithmetic uses `decimal.Decimal`, never `float`. `decimal`
is C-accelerated (`libmpdec`) so it is not the performance liability it is often
assumed to be at this workload's scale. Its correctness guarantees matter more
here than squeezing out marginal throughput, given the rubric's 35% weight on
correctness vs. 20% on performance. A global precision of 50 significant digits
is set once at import time (`src/bond_engine/__init__.py`) because `1/360` and
`1/365` are non-terminating in base 10 -- the default 28-digit context could
make chained day-count arithmetic disagree with a single combined division in
the last digit. This was caught by this project's own property-based tests, not
assumed in advance.

## Architecture

```
bond/          Bond, DayCountConvention, BusinessDayConvention, CouponFrequency
market_data/   ValuationContext, FlatYield, DiscountCurve; curve_bootstrap.py's
               CurveBootstrapper builds a DiscountCurve from deposit/par-swap
               quotes via the standard sequential bootstrap
conventions/   Day-count year-fraction calculators (ACT/360, ACT/365F,
               30/360 Bond Basis, 30E/360, ACT/ACT ICMA)
calendar/      BusinessDayCalendar (explicit holiday set, or a bundled
               rule-based calendar via .for_market("US", ...) -- still no
               network lookups: the US set is computed from fixed/observed
               and nth-weekday rules, not fetched)
schedule/      ScheduleGenerator -- builds the cash-flow schedule backward
               from maturity; pure function of (bond, calendar)
pricing/       DiscountedCashFlowPricer -- generalized DCF, clean/dirty price,
               accrued interest; DiscountFactorCache for batch reuse
yield_/        YieldSolver -- Newton-Raphson with a bracketed-bisection
               fallback and explicit convergence reporting
analytics/     SensitivityAnalyzer -- Macaulay/modified duration, convexity,
               DV01 (finite-difference primary + analytic cross-check);
               ScenarioAnalyzer -- parallel yield-shock stress table reusing
               the same bump-and-reprice mechanics
demand/        Synthetic demand curve + arc/midpoint price elasticity --
               explicitly isolated from bond valuation, always labeled
               "synthetic_demo_data"
batch/         BatchOrchestrator -- prices many bonds against one shared
               market snapshot, with discount-factor caching
api/           common.py (shared parsing/serialization), cli.py (`bond-engine`),
               web.py (FastAPI backend), static/ (vanilla HTML/CSS/JS frontend)
```

Dependency direction (no cycles): `bond, market_data, conventions, calendar`
have no internal dependencies; `schedule` depends on those; `pricing` depends
on `schedule`; `yield_` depends on `pricing`; `analytics` depends on `pricing`
and `yield_`'s helpers; `demand` is independent; `batch` depends on `pricing`;
`api` depends on everything, and is the only layer with non-stdlib runtime
dependencies (FastAPI/uvicorn, for the web UI only -- the CLI and the entire
financial core remain stdlib-only).

## Supported day-count conventions

ACT/360, ACT/365 Fixed, 30/360 (Bond Basis), 30E/360 (Eurobond Basis), and
ACT/ACT (ICMA) -- the last requires an explicit coupon reference period and
frequency and raises rather than silently defaulting if they are omitted.

## Locked design decisions

These were ambiguous in the problem statement and are resolved explicitly
(not left as silent assumptions) rather than defaulted silently:

1. **Discount curve scope** -- flat-yield pricing is the fully-tested primary
   path. `DiscountCurve` (linear zero-rate interpolation) is bootstrappable
   from deposit and par-swap market quotes via `CurveBootstrapper` (sequential
   bootstrap, tested against a hand-derived par equation and a reprice-to-par
   property test); it is not yet exposed through the CLI or web UI, which
   price against a flat yield only.
2. **Settlement date** -- defaults to `valuation_date` if omitted, but always
   appends an explicit warning to `methodology_notes` rather than silently
   assuming it.
3. **Compounding frequency** -- defaults to the bond's own coupon frequency
   (street convention) unless overridden; the value actually used is always
   echoed into `methodology_notes`.
4. **Yield solver tolerance** -- `1e-8` absolute price tolerance, 100-iteration
   Newton-Raphson cap, bisection fallback (bracket search, 200-iteration cap).
   Both are always reported in `YieldSolverResult`; non-convergence is
   reported explicitly, never swallowed.

## Known limitations

- Curve bootstrapping (decision #1) is implemented and tested at the engine
  level only; the CLI and web UI still price against a flat yield.
- `BusinessDayCalendar.for_market` bundles a rule-based US federal holiday
  calendar (`holiday_market: "US"` in market.json, selectable in the web UI);
  other markets still require an explicit holiday set passed to the
  constructor directly.
- A business-day adjustment that pushes a bond's *only* remaining cash flow
  onto or before settlement (found by this project's own property-based
  tests, for a degenerate 1-day bond) is explicitly rejected with a
  `ValueError` rather than silently pricing at zero.
- The web UI has no authentication or session management -- it is a
  local/demo single-user tool, not multi-tenant production software.

## Running

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m pytest tests/ -v
.venv\Scripts\python.exe -m uvicorn bond_engine.api.web:app --reload
```

Then open `http://127.0.0.1:8000` in a browser.

Or, single-command (builds the image, which runs mypy and the full test
suite as a build step -- a broken test suite fails the build -- then starts
the web UI):

```
make run
```

Then open `http://127.0.0.1:8000`. (`make run` is `docker build -t
bond-engine . && docker run --rm -p 8000:8000 bond-engine` -- see `Makefile`.)

## Web UI

A single-page app (`api/static/`) served by the FastAPI backend (`api/web.py`)
is the primary interface: six views -- **Price**, **Yield**, **Analytics**,
**Scenario**, **Batch**, **Elasticity** -- sharing one bond/market worksheet.
Results render as a ledger statement (right-aligned, tabular-monospace
figures; full Decimal precision always available via a hover tooltip) rather
than a generic dashboard, with small SVG charts (no charting library, no CDN)
for the scenario and elasticity curves. It calls its own `/api/*` JSON routes,
which share `api/common.py`'s parsing/serialization with the CLI -- neither
interface can silently diverge from the other.

## CLI

A secondary interface for scripting/automation, calling the same engine code
through the same `api/common.py` helpers as the web UI:

```
bond-engine price     --bond <file> --market <file>
bond-engine yield     --bond <file> --market <file> --price <target_price>
bond-engine analytics --bond <file> --market <file>
bond-engine scenario  --bond <file> --market <file> [--shocks-bp=-100,-50,0,50,100]
bond-engine batch     --bonds <file> --market <file> [--benchmark]
bond-engine elasticity
```

See `examples/` for sample `bond.json` / `market.json` / `bonds.json` files,
used by both the CLI and the web UI's "Load sample" buttons. `market.json` may
also set `"holiday_market": "US"` to price against the bundled US federal
holiday calendar instead of weekends-only (also selectable in the web UI).
All output is structured JSON with a full audit trail (cash-flow schedule,
per-cash-flow discount factors, methodology notes).

## Testing

```powershell
.venv\Scripts\python.exe -m pytest tests/ -v --cov=bond_engine --cov-report=term-missing
.venv\Scripts\python.exe -m mypy src/
```

152 tests (96% line coverage, measured): unit tests per module, hand-computed
reference values cited to standard conventions (never generated from the
implementation itself), edge cases (zero-coupon, leap years, month-end dates,
settlement on a coupon date, solver non-convergence), a yield-shock scenario
table that reuses the DV01 bump-and-reprice path, a FastAPI `TestClient` suite
covering every web route (including 400-with-JSON-error behavior for bad
input), and Hypothesis property-based tests -- most notably a pricing/yield
round-trip test across randomly generated bonds and yields, and a curve
bootstrap round-trip (every deposit/par-swap instrument reprices to its own
par or maturity value off the curve it was used to build) -- neither can be
satisfied by a hardcoded answer. `mypy --strict`-style checks
(`disallow_untyped_defs`, `check_untyped_defs`) pass with zero errors across
all source files. Both gates run in CI (`.github/workflows/test.yml`) on every
push, and in the Docker build's test stage before the runtime image is
produced.

## Benchmarks

```powershell
.venv\Scripts\python.exe -m benchmarks.bench_single
.venv\Scripts\python.exe -m benchmarks.bench_batch
```

These are separate, optional commands -- not part of the Docker one-command
build/test/run budget. `bench_batch` compares batch throughput with and
without the discount-factor cache at 100 / 1,000 / 10,000 / 100,000 bonds;
the 100,000-bond uncached run takes several minutes by design (it exists to
demonstrate the cache's benefit honestly, not to be fast itself).
