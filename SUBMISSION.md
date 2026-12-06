# SUBMISSION — Problem 1: High-Precision Bond Pricing Engine

**Candidate Name:** Vikkram S L
**Institution & Roll Identifier:** Vellore Institute of Technology | 23BCE1121
**GitHub Repository Link:** https://github.com/Vkkrm14/BondForge
**Target Commit Hash:** 5d5dee03ee8a67d2fda34cca48d742f3e663b8e3

## 1. Problem Definition

A deterministic, high-throughput bond pricing engine: term-sheet
interpretation, day-count conventions, cash-flow schedule generation, DCF
valuation (clean/dirty price, accrued interest), yield calculation, price
sensitivity, and price elasticity — grounded in fixed-income mathematics,
no AI/ML in the valuation path, no hardcoded prices, reproducible output.

## 2. Solution Approach & Use Case

User flow: enter a bond's terms and a market snapshot (flat yield, or a
bootstrapped curve at the engine level) via the web UI or CLI; the engine
builds the cash-flow schedule, discounts to clean/dirty price and accrued
interest, optionally solves back to a yield, and returns risk analytics
plus a full audit trail. Trade-off: four ambiguous points (curve scope,
missing settlement date, compounding default, solver tolerance) are
resolved explicitly, echoed into `methodology_notes` for auditability.

## 3. User Interface Design

A single-page web UI (FastAPI backend, vanilla HTML/CSS/JS, no build
step/CDN) is the primary interface, sharing one parsing/serialization
module with the CLI so neither can silently diverge. Six views — Price,
Yield, Analytics, Scenario, Batch, Elasticity — share one worksheet;
results render as a ledger (tabular-mono, full precision on hover), with
small client-drawn SVG charts for scenario/elasticity curves.

## 4. System Architecture & Technical Approach

The brief's `P = Σ CF(t)/(1+y)^t` generalizes to `DF_i = (1+y/m)^(−m·t_i)`,
`m` = compounding frequency (default: coupon frequency), `t_i` = a
day-count year fraction from settlement, not an assumed whole year. Ten
single-responsibility modules, acyclic graph: `bond/`, `conventions/`,
`calendar/` (rule-based US holidays), `market_data/`
(`CurveBootstrapper`: deposit/par-swap bootstrap) at the base;
`schedule/` on those four; `pricing/` on `schedule/`; `yield_` on
`pricing/`; `analytics/` on both; `demand/` independent (synthetic);
`batch/` on `pricing/`; `api/` on top, the only layer with non-stdlib
deps. `decimal.Decimal` (50-digit precision), never `float`:
C-accelerated (`libmpdec`) — correctness without the throughput cost a
naive choice implies.

## 5. Invariants, Concurrency & Edge Conditions

No concurrency in the core path — determinism outweighs parallel
throughput; batch is the performance story. Invariants are tested, not
assumed: day-count additivity/monotonicity; schedule dates strictly
increasing with principal paid once; price strictly decreasing in yield;
and a Hypothesis test pricing a random bond/yield, solving back, and
asserting recovery — unsatisfiable by a hardcoded answer. Property-based
testing plus an 8-angle review caught four real bugs: a `Decimal`
28-digit default made chained day-count divisions disagree with a
combined one (raised to 50 digits); a business-day adjustment collapsing
a bond's only cash flow onto settlement caused a silent zero price (now
rejected); ACT/ACT ICMA passed the same two dates as both range and
period context, collapsing time-to-payment to 1.0 (fixed with a
stub-plus-whole-periods calculation); and accrued interest double-counted
a just-paid coupon under PRECEDING. Each has its own regression test.

## 6. Empirical Benchmarks & Performance Metrics

Measured, not estimated, on Python 3.13.2 / Windows 11 (AMD64), 50-digit
Decimal precision: single-bond pricing (1,000 reps) — p50 0.75ms, p95
0.80ms, mean 0.76ms. Batch at 100/1,000/10,000/100,000 bonds on one
snapshot: with the discount-factor cache, ~2,300–3,000 bonds/sec across
all sizes; without it, ~780–840 bonds/sec — a ~3× gain from caching.
Peak memory at 100,000 bonds: 730MB, scaling linearly. A clean, no-cache
`docker build` (deps, `mypy` clean, 152 tests at 96% coverage) completes
in ~55-60s, UI answering within 2s, inside the 3-minute budget; same
gates run in CI. Baseline: every bond in a batch shares one flat-yield
snapshot.

## 7. Trade-Off Analysis & Scalability Limits

The bundled holiday calendar and `CurveBootstrapper` are implemented and
tested; only the calendar is wired into CLI/web, bootstrapping stays
engine-level, only "US" is bundled — documented, not hidden. Both stay
deterministic: the bootstrap is closed-form, no iterative solver; the
calendar is rule-based, never network-fetched. The discount-factor cache
is keyed by object identity, valid only within one snapshot. At 10×
today's largest tested batch (1,000,000 bonds), two bottlenecks dominate:
`Decimal`'s per-operation cost versus `float`, and a single-process batch
loop. Remediation: shard across a `multiprocessing.Pool` (pricing is
embarrassingly parallel per bond given one shared, read-only snapshot).
The web UI has no auth — a local/demo tool.

## 8. AI Assistance Audit Log (Mandatory)

**AI Tool Utilized:** Claude Code (Anthropic) was used as an assisting development utility for code generation, module-level implementation support, testing, and code review. The developer independently made all major architectural decisions, defined the system design, selected financial methodologies, and directed the implementation.

**Identified Error and Resolution:** During an eight-angle review, four bugs were identified and fixed, each with a dedicated regression test. One example was a CSS visibility issue where a `display: grid` rule overrode the HTML `[hidden]` attribute, causing Batch interface elements to appear within the Price view. The developer diagnosed this through live browser inspection and resolved it using `[hidden] { display: none !important; }`. Financial formulas were also independently verified against established references, including the ISDA 2006 Definitions and Fabozzi's work on convexity. All final implementation decisions and validation remained the developer's responsibility.
