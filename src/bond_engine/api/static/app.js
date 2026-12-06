// Bond Ledger front end. Talks only to this app's own /api/* routes; renders
// results as a ledger-style statement rather than a generic dashboard card.

const DAY_COUNT_LABELS = {
  ACT_ACT_ICMA: "ACT/ACT (ICMA)",
  ACT_360: "ACT/360",
  ACT_365F: "ACT/365 (Fixed)",
  THIRTY_360_BOND: "30/360 (Bond Basis)",
  THIRTY_E_360: "30E/360 (Eurobond)",
};

const BUSINESS_DAY_LABELS = {
  FOLLOWING: "Following",
  MODIFIED_FOLLOWING: "Modified following",
  PRECEDING: "Preceding",
  NONE: "None (no adjustment)",
};

const COUPON_FREQUENCY_LABELS = {
  ZERO_COUPON: "Zero-coupon",
  ANNUAL: "Annual",
  SEMI_ANNUAL: "Semi-annual",
  QUARTERLY: "Quarterly",
  MONTHLY: "Monthly",
};

const CALC_TABS = ["price", "yield", "analytics", "scenario"];

const TABS = {
  price: {
    title: "Price a bond",
    dek: "Enter a bond's terms and a market snapshot to get its dirty price, clean price, accrued interest, and full cash-flow ledger.",
    endpoint: "/api/price",
    buttonLabel: "Calculate price",
    extraFields: null,
    emptyText: "Enter a bond and market snapshot, then calculate a price to see the cash-flow ledger.",
    render: renderPrice,
  },
  yield: {
    title: "Solve for yield",
    dek: "Given a target price, the solver runs the discounted cash-flow calculation backwards to find the implied yield to maturity.",
    endpoint: "/api/yield",
    buttonLabel: "Solve for yield",
    extraFields: () =>
      `<div class="field-row"><label for="f-target-price">Target price</label><input id="f-target-price" required /></div>`,
    emptyText: "Enter a target price, then solve to see the recovered yield and convergence details.",
    render: renderYield,
  },
  analytics: {
    title: "Risk analytics",
    dek: "Macaulay and modified duration, convexity, and DV01 — computed from the same cash-flow schedule and discount factors as the price.",
    endpoint: "/api/analytics",
    buttonLabel: "Run analytics",
    extraFields: null,
    emptyText: "Run analytics to see duration, convexity, and DV01 with its cross-check.",
    render: renderAnalytics,
  },
  scenario: {
    title: "Yield-shock scenario",
    dek: "Reprices the same bond across a parallel yield-shock ladder, reusing the DV01 bump-and-reprice path.",
    endpoint: "/api/scenario",
    buttonLabel: "Run scenario",
    extraFields: () =>
      `<div class="field-row"><label for="f-shocks-bp">Shocks, bp (optional, comma-separated)</label><input id="f-shocks-bp" placeholder="-200,-100,-50,0,50,100,200" /></div>`,
    emptyText: "Run the scenario to see price across a parallel yield-shock ladder.",
    render: renderScenario,
  },
};

let currentTab = "price";

document.addEventListener("DOMContentLoaded", async () => {
  await loadMeta();
  wireNav();
  wireForms();
  switchTab("price");
});

// ---------- setup ----------

async function fetchJSON(url) {
  const res = await fetch(url);
  return res.json();
}

function val(id) {
  const el = document.getElementById(id);
  return el ? el.value.trim() : "";
}

function setVal(id, v) {
  const el = document.getElementById(id);
  if (el) el.value = v ?? "";
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function num(value, places = 6) {
  const n = Number(value);
  const display = Number.isFinite(n) ? n.toFixed(places) : String(value);
  return `<span title="${escapeHtml(String(value))}">${display}</span>`;
}

function fillSelect(id, options) {
  const el = document.getElementById(id);
  el.innerHTML = options.map((o) => `<option value="${o.value}">${escapeHtml(o.label)}</option>`).join("");
}

async function loadMeta() {
  const meta = await fetchJSON("/api/meta");
  fillSelect(
    "f-coupon-frequency",
    meta.coupon_frequencies.map((c) => ({ value: c.name, label: COUPON_FREQUENCY_LABELS[c.name] || c.name }))
  );
  fillSelect(
    "f-day-count",
    meta.day_count_conventions.map((v) => ({ value: v, label: DAY_COUNT_LABELS[v] || v }))
  );
  fillSelect(
    "f-business-day",
    meta.business_day_conventions.map((v) => ({ value: v, label: BUSINESS_DAY_LABELS[v] || v }))
  );
}

// ---------- navigation ----------

function wireNav() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.page));
  });
}

function switchTab(tabKey) {
  currentTab = tabKey;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === tabKey));

  const isCalc = CALC_TABS.includes(tabKey);
  document.getElementById("calc-layout").hidden = !isCalc;
  document.getElementById("page-batch").hidden = tabKey !== "batch";
  document.getElementById("page-elasticity").hidden = tabKey !== "elasticity";

  if (isCalc) {
    const tab = TABS[tabKey];
    document.getElementById("page-title").textContent = tab.title;
    document.getElementById("page-dek").textContent = tab.dek;
    document.getElementById("calc-btn").textContent = tab.buttonLabel;
    document.getElementById("extra-fields").innerHTML = tab.extraFields ? tab.extraFields() : "";
    document.getElementById("ledger").innerHTML = `<div class="ledger-empty">${tab.emptyText}</div>`;
  } else if (tabKey === "batch") {
    document.getElementById("page-title").textContent = "Batch-price many bonds";
    document.getElementById("page-dek").textContent =
      "Price a list of bonds against one shared market snapshot, with discount-factor cache timing.";
  } else if (tabKey === "elasticity") {
    document.getElementById("page-title").textContent = "Price elasticity of demand";
    document.getElementById("page-dek").textContent =
      "A synthetic, clearly labeled demonstration — never real observed market demand.";
  }
}

// ---------- shared bond/market worksheet ----------

function gatherBond() {
  const bond = {
    bond_id: val("f-bond-id"),
    issuer: val("f-issuer"),
    currency: val("f-currency"),
    face_value: val("f-face-value"),
    coupon_rate: val("f-coupon-rate"),
    coupon_frequency: val("f-coupon-frequency"),
    issue_date: val("f-issue-date"),
    maturity_date: val("f-maturity-date"),
    day_count_convention: val("f-day-count"),
    business_day_convention: val("f-business-day"),
    redemption_value: val("f-redemption") || "100",
  };
  const firstCoupon = val("f-first-coupon");
  if (firstCoupon) bond.first_coupon_date = firstCoupon;
  return bond;
}

function gatherMarket(prefix = "f") {
  const market = {
    valuation_date: val(`${prefix}-valuation-date`),
    flat_yield: val(`${prefix}-flat-yield`),
  };
  const settlement = val(`${prefix}-settlement-date`);
  if (settlement) market.settlement_date = settlement;
  const compounding = val(`${prefix}-compounding`);
  if (compounding) market.compounding_frequency = parseInt(compounding, 10);
  const holidayMarket = val(`${prefix}-holiday-market`);
  if (holidayMarket) market.holiday_market = holidayMarket;
  return market;
}

function fillBondFields(bond) {
  setVal("f-bond-id", bond.bond_id);
  setVal("f-issuer", bond.issuer);
  setVal("f-currency", bond.currency);
  setVal("f-face-value", bond.face_value);
  setVal("f-coupon-rate", bond.coupon_rate);
  setVal("f-coupon-frequency", bond.coupon_frequency);
  setVal("f-issue-date", bond.issue_date);
  setVal("f-maturity-date", bond.maturity_date);
  setVal("f-day-count", bond.day_count_convention);
  setVal("f-business-day", bond.business_day_convention);
  setVal("f-redemption", bond.redemption_value || "100");
  setVal("f-first-coupon", bond.first_coupon_date || "");
}

function fillMarketFields(market) {
  setVal("f-valuation-date", market.valuation_date);
  setVal("f-settlement-date", market.settlement_date || "");
  setVal("f-flat-yield", market.flat_yield);
  setVal("f-compounding", market.compounding_frequency || "");
  setVal("f-holiday-market", market.holiday_market || "");
}

// ---------- form wiring ----------

function wireForms() {
  document.getElementById("calc-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const tab = TABS[currentTab];
    const payload = { bond: gatherBond(), market: gatherMarket() };
    if (currentTab === "yield") payload.target_price = val("f-target-price");
    if (currentTab === "scenario") {
      const shocksRaw = val("f-shocks-bp");
      if (shocksRaw) payload.shocks_bp = shocksRaw.split(",").map((s) => parseInt(s.trim(), 10));
    }
    await runCalc(tab, payload);
  });

  document.getElementById("sample-btn").addEventListener("click", async () => {
    const ex = await fetchJSON("/api/examples");
    fillBondFields(ex.bond);
    fillMarketFields(ex.market);
  });

  document.getElementById("batch-sample-btn").addEventListener("click", async () => {
    const ex = await fetchJSON("/api/examples");
    document.getElementById("batch-bonds").value = JSON.stringify(ex.bonds_batch, null, 2);
    setVal("b-valuation-date", ex.market.valuation_date);
    setVal("b-settlement-date", ex.market.settlement_date || "");
    setVal("b-flat-yield", ex.market.flat_yield);
  });

  document.getElementById("batch-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ledgerEl = document.getElementById("batch-ledger");
    let bonds;
    try {
      bonds = JSON.parse(document.getElementById("batch-bonds").value);
    } catch (err) {
      ledgerEl.innerHTML = renderError("Bonds JSON is not valid: " + err.message);
      return;
    }
    const market = gatherMarket("b");
    ledgerEl.innerHTML = '<div class="ledger-empty">Pricing batch…</div>';
    try {
      const res = await fetch("/api/batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bonds, market }),
      });
      const data = await res.json();
      if (!res.ok) {
        ledgerEl.innerHTML = renderError(data.error || "Unknown error");
        return;
      }
      ledgerEl.innerHTML = renderBatch(data);
    } catch (err) {
      ledgerEl.innerHTML = renderError(String(err));
    }
  });

  document.getElementById("elasticity-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const ledgerEl = document.getElementById("elasticity-ledger");
    const params = new URLSearchParams({
      base_price: val("e-base-price"),
      base_quantity: val("e-base-quantity"),
      elasticity_hint: val("e-hint"),
      price_points: val("e-points"),
    });
    ledgerEl.innerHTML = '<div class="ledger-empty">Generating…</div>';
    try {
      const res = await fetch("/api/elasticity?" + params.toString());
      const data = await res.json();
      if (!res.ok) {
        ledgerEl.innerHTML = renderError(data.error || "Unknown error");
        return;
      }
      ledgerEl.innerHTML = renderElasticity(data);
    } catch (err) {
      ledgerEl.innerHTML = renderError(String(err));
    }
  });
}

async function runCalc(tab, payload) {
  const ledgerEl = document.getElementById("ledger");
  ledgerEl.innerHTML = '<div class="ledger-empty">Calculating…</div>';
  try {
    const res = await fetch(tab.endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) {
      ledgerEl.innerHTML = renderError(data.error || "Unknown error");
      return;
    }
    ledgerEl.innerHTML = tab.render(data);
  } catch (err) {
    ledgerEl.innerHTML = renderError(String(err));
  }
}

function renderError(msg) {
  return `<div class="ledger-error"><span class="label">Could not complete the calculation</span>${escapeHtml(msg)}</div>`;
}

function notesBlock(notes) {
  if (!notes || !notes.length) return "";
  return `<div class="notes"><strong>Methodology notes</strong><ul>${notes
    .map((n) => `<li>${escapeHtml(n)}</li>`)
    .join("")}</ul></div>`;
}

// ---------- renderers ----------

function renderPrice(data) {
  const p = data.pricing;
  const rows = data.ledger
    .map(
      (cf, i) => `
    <tr class="${cf.is_stub ? "is-stub" : ""}">
      <td>${i + 1}</td>
      <td>${cf.payment_date}</td>
      <td>${num(cf.coupon_amount, 4)}</td>
      <td>${num(cf.principal_amount, 4)}</td>
      <td>${num(cf.total_amount, 4)}</td>
      <td>${num(cf.discount_factor, 8)}</td>
      <td>${num(cf.present_value, 6)}</td>
    </tr>`
    )
    .join("");
  return `
    <div class="stat-row">
      <div class="stat"><span class="stat-label">Dirty price</span><span class="stat-value">${num(p.dirty_price, 6)}</span></div>
      <div class="stat"><span class="stat-label">Clean price</span><span class="stat-value">${num(p.clean_price, 6)}</span></div>
      <div class="stat"><span class="stat-label">Accrued interest</span><span class="stat-value">${num(p.accrued_interest, 6)}</span></div>
      <div class="stat"><span class="stat-label">Settlement date</span><span class="stat-value" style="font-size:16px">${p.settlement_date}</span></div>
    </div>
    <h3>Cash-flow ledger</h3>
    <table class="ledger-table">
      <thead><tr><th>#</th><th>Payment date</th><th>Coupon</th><th>Principal</th><th>Total</th><th>Discount factor</th><th>Present value</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
    ${notesBlock(p.methodology_notes)}
  `;
}

function renderYield(data) {
  const badgeClass = data.converged ? "converged" : "not-converged";
  const badgeText = data.converged ? "Converged" : "Did not converge";
  const yieldDisplay = data.yield_value !== null ? num(data.yield_value, 6) : "—";
  const messages = (data.messages || []).map((m) => `<li>${escapeHtml(m)}</li>`).join("");
  return `
    <div class="stat-row">
      <div class="stat"><span class="stat-label">Yield to maturity <span class="badge ${badgeClass}">${badgeText}</span></span><span class="stat-value">${yieldDisplay}</span></div>
      <div class="stat"><span class="stat-label">Method</span><span class="stat-value" style="font-size:15px">${data.method}</span></div>
      <div class="stat"><span class="stat-label">Iterations</span><span class="stat-value">${data.iterations}</span></div>
      <div class="stat"><span class="stat-label">Final price error</span><span class="stat-value">${num(data.final_price_error, 10)}</span></div>
    </div>
    ${messages ? `<div class="notes"><strong>Solver messages</strong><ul>${messages}</ul></div>` : ""}
    <p class="help-text">Tolerance: ${data.tolerance}</p>
  `;
}

function renderAnalytics(data) {
  return `
    <div class="stat-row">
      <div class="stat"><span class="stat-label">Macaulay duration</span><span class="stat-value">${num(data.macaulay_duration, 4)}</span></div>
      <div class="stat"><span class="stat-label">Modified duration</span><span class="stat-value">${num(data.modified_duration, 4)}</span></div>
      <div class="stat"><span class="stat-label">Convexity</span><span class="stat-value">${num(data.convexity, 4)}</span></div>
      <div class="stat"><span class="stat-label">DV01</span><span class="stat-value">${num(data.dv01, 6)}</span></div>
    </div>
    <h3>Cross-check</h3>
    <table class="ledger-table">
      <thead><tr><th>Metric</th><th>Value</th></tr></thead>
      <tbody>
        <tr><td>DV01 (finite-difference)</td><td>${num(data.dv01, 8)}</td></tr>
        <tr><td>DV01 (analytic, duration-based)</td><td>${num(data.dv01_cross_check, 8)}</td></tr>
        <tr><td>Yield used</td><td>${num(data.yield_used, 6)}</td></tr>
        <tr><td>Price used</td><td>${num(data.price_used, 6)}</td></tr>
      </tbody>
    </table>
  `;
}

function renderScenario(data) {
  const zero = data.scenarios.find((s) => s.shock_bp === 0 && !s.error);
  const basePrice = zero ? Number(zero.price) : null;
  const rows = data.scenarios
    .map((s) => {
      const sign = s.shock_bp >= 0 ? "+" : "";
      if (s.error) {
        return `<tr><td>${sign}${s.shock_bp} bp</td><td colspan="4">${escapeHtml(s.error)}</td></tr>`;
      }
      const cls = s.shock_bp === 0 ? "shock-zero" : "";
      const changeClass = Number(s.price_change) > 0 ? "up" : Number(s.price_change) < 0 ? "down" : "";
      return `<tr class="${cls}">
        <td>${sign}${s.shock_bp} bp</td>
        <td>${num(s.yield_value, 4)}</td>
        <td>${num(s.price, 6)}</td>
        <td class="${changeClass}">${num(s.price_change, 6)}</td>
        <td class="${changeClass}">${(Number(s.pct_change) * 100).toFixed(3)}%</td>
      </tr>`;
    })
    .join("");
  return `
    <h3>Yield-shock stress table</h3>
    <p class="help-text">Base yield: ${num(data.base_yield, 4)}</p>
    <div class="chart-wrap">${lineChart(
      data.scenarios.filter((s) => !s.error).map((s) => ({ x: s.shock_bp, y: Number(s.price) })),
      { highlightX: 0, baseline: basePrice, xSuffix: "bp" }
    )}</div>
    <table class="ledger-table">
      <thead><tr><th>Shock</th><th>Yield</th><th>Price</th><th>&Delta; price</th><th>&Delta; %</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

function renderBatch(data) {
  const rows = data.results
    .map(
      (r) => `
    <tr>
      <td>${escapeHtml(r.bond_id)}</td>
      <td>${num(r.dirty_price, 6)}</td>
      <td>${num(r.clean_price, 6)}</td>
      <td>${num(r.accrued_interest, 6)}</td>
    </tr>`
    )
    .join("");
  const errorRows = (data.errors || [])
    .map(([id, msg]) => `<tr><td>${escapeHtml(id)}</td><td colspan="3">${escapeHtml(msg)}</td></tr>`)
    .join("");
  const t = data.timing;
  return `
    <div class="stat-row">
      <div class="stat"><span class="stat-label">Bonds priced</span><span class="stat-value">${data.bonds_processed}</span></div>
      <div class="stat"><span class="stat-label">Total time</span><span class="stat-value">${t.total_time_ms.toFixed(2)} ms</span></div>
      <div class="stat"><span class="stat-label">Cache hits / misses</span><span class="stat-value" style="font-size:16px">${t.cache_hits} / ${t.cache_misses}</span></div>
      <div class="stat"><span class="stat-label">Errors</span><span class="stat-value ${data.errors.length ? "down" : ""}">${data.errors.length}</span></div>
    </div>
    <h3>Results</h3>
    <table class="ledger-table">
      <thead><tr><th>Bond ID</th><th>Dirty price</th><th>Clean price</th><th>Accrued interest</th></tr></thead>
      <tbody>${rows}${errorRows}</tbody>
    </table>
  `;
}

function renderElasticity(data) {
  const e = data.elasticity;
  const rows = data.demand_curve
    .map((p) => `<tr><td>${num(p.price, 2)}</td><td>${num(p.quantity, 2)}</td><td>${escapeHtml(p.label)}</td></tr>`)
    .join("");
  return `
    <div class="stat-row">
      <div class="stat"><span class="stat-label">Price elasticity</span><span class="stat-value">${num(e.price_elasticity, 4)}</span></div>
      <div class="stat"><span class="stat-label">Interpretation</span><span class="stat-value" style="font-size:16px">${e.interpretation.replace(/_/g, " ")}</span></div>
      <div class="stat"><span class="stat-label">Method</span><span class="stat-value" style="font-size:16px">${e.method.replace(/_/g, " ")}</span></div>
      <div class="stat"><span class="stat-label">Data source</span><span class="stat-value" style="font-size:12.5px">${e.data_source.replace(/_/g, " ")}</span></div>
    </div>
    <div class="chart-wrap">${lineChart(
      data.demand_curve.map((p) => ({ x: Number(p.price), y: Number(p.quantity) })),
      { xSuffix: "" }
    )}</div>
    <h3>Demand curve (synthetic)</h3>
    <table class="ledger-table">
      <thead><tr><th>Price</th><th>Quantity</th><th>Label</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

// ---------- chart ----------

function lineChart(points, opts = {}) {
  if (points.length < 2) return "";
  const w = 640,
    h = 220,
    pad = 40;
  const xs = points.map((p) => p.x),
    ys = points.map((p) => p.y);
  const xMin = Math.min(...xs),
    xMax = Math.max(...xs);
  const yMin = Math.min(...ys),
    yMax = Math.max(...ys);
  const xScale = (x) => pad + ((x - xMin) / (xMax - xMin || 1)) * (w - 2 * pad);
  const yScale = (y) => h - pad - ((y - yMin) / (yMax - yMin || 1)) * (h - 2 * pad);
  const baseline = opts.baseline;

  const path = points.map((p, i) => `${i === 0 ? "M" : "L"}${xScale(p.x).toFixed(1)},${yScale(p.y).toFixed(1)}`).join(" ");
  const dots = points
    .map((p) => {
      let color = "#9c7a3c";
      if (baseline != null) color = p.y > baseline ? "#2f5d4e" : p.y < baseline ? "#7a3030" : "#9c7a3c";
      return `<circle cx="${xScale(p.x).toFixed(1)}" cy="${yScale(p.y).toFixed(1)}" r="3.5" fill="${color}"><title>${p.x}${opts.xSuffix || ""}: ${p.y.toFixed(4)}</title></circle>`;
    })
    .join("");

  return `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="Chart">
    <line x1="${pad}" y1="${h - pad}" x2="${w - pad}" y2="${h - pad}" stroke="#cfc5aa" />
    <line x1="${pad}" y1="${pad}" x2="${pad}" y2="${h - pad}" stroke="#cfc5aa" />
    <path d="${path}" fill="none" stroke="#9c7a3c" stroke-width="2" />
    ${dots}
    <text class="axis-label" x="${pad}" y="${h - pad + 16}">${xMin}${opts.xSuffix || ""}</text>
    <text class="axis-label" x="${w - pad}" y="${h - pad + 16}" text-anchor="end">${xMax}${opts.xSuffix || ""}</text>
    <text class="axis-label" x="${pad - 6}" y="${pad + 4}" text-anchor="end">${yMax.toFixed(2)}</text>
    <text class="axis-label" x="${pad - 6}" y="${h - pad}" text-anchor="end">${yMin.toFixed(2)}</text>
  </svg>`;
}
