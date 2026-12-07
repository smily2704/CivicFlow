"use strict";

const state = {
  session: null,
  baseUrl: "http://127.0.0.1:8000",
  client: null,
};

const $ = (id) => document.getElementById(id);

function esc(value) {
  return String(value === undefined || value === null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function badge(value) {
  return `<span class="badge ${esc(value)}">${esc(value)}</span>`;
}

function log(message) {
  const line = `[${new Date().toLocaleTimeString()}] ${message}`;
  const el = $("log");
  el.textContent = el.textContent === "ready" ? line : el.textContent + "\n" + line;
  el.scrollTop = el.scrollHeight;
}

async function api(path, options) {
  const opts = options || {};
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const res = await fetch(path, init);
  const text = await res.text();
  let data = null;
  if (text) {
    try { data = JSON.parse(text); } catch (_) { data = text; }
  }
  if (!res.ok) {
    const detail = data && typeof data === "object" && data.detail
      ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail))
      : res.statusText;
    throw new Error(`${init.method} ${path} -> HTTP ${res.status}: ${detail}`);
  }
  return data;
}

function renderTable(columns, rows) {
  if (!rows || !rows.length) {
    return '<div class="muted" style="padding:12px 14px">No rows.</div>';
  }
  const head = columns.map((c) => `<th>${esc(c.label)}</th>`).join("");
  const body = rows.map((row) => {
    const cells = columns.map((c) => {
      const value = c.render ? c.render(row) : esc(row[c.key]);
      return `<td>${c.render ? value : esc(value)}</td>`;
    }).join("");
    return `<tr>${cells}</tr>`;
  }).join("");
  return `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function query(extra) {
  const params = new URLSearchParams();
  if (state.session) params.set("session", state.session);
  Object.entries(extra || {}).forEach(([k, v]) => params.set(k, v));
  const qs = params.toString();
  return qs ? "?" + qs : "";
}

/* ------------------------------ health -------------------------------- */
async function checkHealth() {
  const el = $("health");
  try {
    const h = await api("/api/health");
    el.textContent = `${h.app} ${h.version} · ${h.status}`;
    el.className = "health health-ok";
    $("version").textContent = `${h.app} ${h.version}`;
    return h;
  } catch (err) {
    el.textContent = "API unreachable";
    el.className = "health health-bad";
    log(err.message);
    return null;
  }
}

/* ----------------------------- overview -------------------------------- */
async function loadOverview() {
  const grid = $("statGrid");
  const meta = $("sessionMeta");
  if (!state.session) {
    grid.innerHTML = "";
    meta.textContent = "No session captured yet. Run discovery to begin.";
    return;
  }
  const [traces, endpoints, deps, workflow] = await Promise.all([
    api("/api/traces" + query()),
    api("/api/endpoints" + query()),
    api("/api/dependencies" + query()),
    api("/api/workflow" + query()),
  ]);
  const stats = [
    { label: "Session", value: state.session },
    { label: "Traces", value: traces.count || 0 },
    { label: "Endpoints", value: endpoints.count || 0 },
    { label: "Dependency instances", value: deps.count || 0 },
    { label: "Graph valid", value: workflow.valid ? "yes" : "no" },
    { label: "Steps in order", value: (workflow.order || []).length },
  ];
  grid.innerHTML = stats.map((s) =>
    `<div class="stat"><div class="value">${esc(s.value)}</div><div class="label">${esc(s.label)}</div></div>`
  ).join("");
  meta.innerHTML =
    `Session <b>${esc(state.session)}</b> · ` +
    `${esc(traces.count || 0)} traces · ${esc(endpoints.count || 0)} endpoints · ` +
    `${esc(deps.count || 0)} dependency instances · graph ` +
    (workflow.valid ? badge("OBSERVED").replace("OBSERVED", "valid") : badge("AMBIGUOUS").replace("AMBIGUOUS", "invalid"));
}

/* ------------------------------ traces --------------------------------- */
async function loadTraces() {
  const data = await api("/api/traces" + query());
  const html = renderTable(
    [
      { label: "#", key: "seq" },
      { label: "Method", key: "method" },
      { label: "Path", key: "path" },
      { label: "Status", key: "status" },
      { label: "Duration (ms)", key: "duration_ms" },
      { label: "Query", render: (t) => esc(JSON.stringify(t.query || {})) },
    ],
    data.traces || []
  );
  $("tracesBody").className = "table-wrap";
  $("tracesBody").innerHTML = html;
  if (!state.session) $("tracesBody").className = "table-wrap muted";
}

/* ----------------------------- endpoints ------------------------------- */
async function loadEndpoints() {
  const data = await api("/api/endpoints" + query());
  const html = renderTable(
    [
      { label: "Operation", key: "operation" },
      { label: "Method", key: "method" },
      { label: "Count", key: "count" },
      { label: "Status", key: "status" },
      { label: "Sample path", key: "sample_path" },
    ],
    data.endpoints || []
  );
  $("endpointsBody").className = "table-wrap";
  $("endpointsBody").innerHTML = html;
}

/* ---------------------------- dependencies ----------------------------- */
async function loadDependencies() {
  const data = await api("/api/dependencies" + query());
  const html = renderTable(
    [
      { label: "Source operation", key: "source_operation" },
      { label: "Source path", key: "source_path" },
      { label: "Destination operation", key: "dest_operation" },
      { label: "Dest param", key: "dest_param" },
      { label: "Location", key: "dest_location" },
      { label: "Confidence", render: (d) => badge(d.confidence) },
      { label: "Note", key: "note" },
    ],
    data.instances || []
  );
  $("depsBody").className = "table-wrap";
  $("depsBody").innerHTML = html;
}

/* ------------------------------ workflow ------------------------------- */
async function loadWorkflow() {
  const wf = await api("/api/workflow" + query());
  const order = (wf.order || []).map((op, i) =>
    `<span class="step"><b>${i + 1}</b>${esc(op)}</span>`
  ).join("") || '<span class="muted">No operations.</span>';

  const edgeTable = renderTable(
    [
      { label: "Source", key: "source" },
      { label: "Destination", key: "dest" },
      { label: "Param", key: "dest_param" },
      { label: "Location", key: "dest_location" },
      { label: "Confidence", render: (e) => badge(e.confidence) },
      { label: "Source path", key: "source_path" },
    ],
    wf.edges || []
  );
  const rejectedTable = renderTable(
    [
      { label: "Source", key: "source" },
      { label: "Destination", key: "dest" },
      { label: "Param", key: "dest_param" },
      { label: "Confidence", render: (r) => badge(r.confidence) },
      { label: "Reason", key: "reason" },
    ],
    wf.rejected || []
  );
  const cycles = wf.cycles && wf.cycles.length
    ? `<p class="muted">Cycles: ${esc(JSON.stringify(wf.cycles))}</p>` : "";

  $("workflowBody").className = "";
  $("workflowBody").innerHTML =
    `<p class="muted">Graph ${wf.valid ? badge("OBSERVED").replace("OBSERVED", "valid") : badge("AMBIGUOUS").replace("AMBIGUOUS", "invalid")} · ${esc((wf.nodes || []).length)} nodes · ${esc((wf.edges || []).length)} edges</p>` +
    `<h2 style="margin-top:14px">Execution order</h2><div class="workflow-order">${order}</div>` +
    `<h2>Edges</h2><div class="table-wrap">${edgeTable}</div>` +
    cycles +
    `<h2 style="margin-top:16px">Rejected dependencies</h2><div class="table-wrap">${rejectedTable}</div>`;
}

/* ------------------------------- client -------------------------------- */
async function generateClient() {
  if (!state.session) {
    log("Run discovery before generating a client.");
    return;
  }
  const filename = $("clientFilename").value.trim() || "court_case_client.py";
  log(`POST /api/generate-client ${filename}`);
  const client = await api("/api/generate-client", {
    method: "POST",
    body: { session: state.session, filename },
  });
  state.client = client;
  $("clientSummary").innerHTML =
    `Generated <b>${esc(client.filename)}</b> · ${esc((client.operations || []).length)} runnable operations · ` +
    `${esc((client.bindings || []).length)} evidence-backed bindings · ${esc((client.skipped || []).length)} skipped. ` +
    (client.skipped && client.skipped.length
      ? `<br><span class="muted">Skipped: ${esc(client.skipped.join(" · "))}</span>`
      : "");
  $("clientCode").className = "code";
  $("clientCode").textContent = client.code || "";
  const dl = $("downloadBtn");
  dl.href = "/api/client/download" + query();
  dl.classList.remove("disabled");
  dl.setAttribute("aria-disabled", "false");
  log(`client written to ${client.path}`);
}

/* ------------------------------- replay -------------------------------- */
async function runReplay() {
  if (!state.session) {
    log("Run discovery and generate a client before replaying.");
    return;
  }
  const baseUrl = $("baseUrl").value.trim() || state.baseUrl;
  log(`POST /api/replay against ${baseUrl}`);
  const report = await api("/api/replay", {
    method: "POST",
    body: { session: state.session, base_url: baseUrl },
  });
  const steps = renderTable(
    [
      { label: "Step", key: "step" },
      { label: "Operation", key: "operation" },
      { label: "OK", render: (s) => badge(s.ok ? "success" : "failed") },
      { label: "HTTP", key: "http_status" },
      { label: "Latency (ms)", key: "latency_ms" },
      { label: "Schema", render: (s) => s.schema_ok === false ? badge("failed") : badge("success") },
      { label: "Extracted", render: (s) => esc(JSON.stringify(s.extracted || {})) },
      { label: "Error", key: "error" },
    ],
    report.steps || []
  );
  $("replayBody").className = "";
  $("replayBody").innerHTML =
    `<p class="muted">Status ${badge(report.status)} · ${esc(report.successful_steps)}/${esc(report.total_steps)} steps ok · ` +
    `${esc(report.total_latency_ms)} ms total · ${esc(report.schema_failures)} schema failures</p>` +
    (report.errors && report.errors.length
      ? `<pre class="log">${esc(report.errors.join("\n"))}</pre>` : "") +
    `<div class="table-wrap">${steps}</div>`;
  log(`replay ${report.status}`);
}

/* -------------------------------- drift -------------------------------- */
async function analyseDrift() {
  let baseline;
  let current;
  try {
    baseline = JSON.parse($("driftBaseline").value);
    current = JSON.parse($("driftCurrent").value);
  } catch (err) {
    log(`drift JSON parse error: ${err.message}`);
    return;
  }
  const operation = $("driftOperation").value.trim() || null;
  log("POST /api/analyze-drift");
  const report = await api("/api/analyze-drift", {
    method: "POST",
    body: { baseline, current, operation },
  });

  const changes = renderTable(
    [
      { label: "Path", key: "path" },
      { label: "Change", render: (c) => badge(c.change) },
      { label: "Baseline", key: "baseline_type" },
      { label: "Current", key: "current_type" },
      { label: "Required", render: (c) => esc(c.required ? "yes" : "no") },
    ],
    report.changes || []
  );
  const impacts = renderTable(
    [
      { label: "Operation", key: "operation" },
      { label: "Affected field", key: "affected_field" },
      { label: "Severity", render: (i) => badge(i.severity === "HIGH" ? "failed" : i.severity === "MEDIUM" ? "INFERRED" : "success") },
      { label: "Breaks", render: (i) => esc(i.breaks ? "yes" : "no") },
      { label: "Detail", key: "detail" },
    ],
    report.impacts || []
  );
  const replacements = renderTable(
    [
      { label: "Removed", key: "removed_path" },
      { label: "Added", key: "added_path" },
      { label: "Note", key: "note" },
    ],
    report.replacements || []
  );

  $("driftBody").className = "";
  $("driftBody").innerHTML =
    `<p class="muted">${esc(report.summary)} ` +
    `Review required: ${report.requires_human_review ? badge("AMBIGUOUS").replace("AMBIGUOUS", "yes") : badge("success").replace("success", "no")}</p>` +
    `<h2>Changes</h2><div class="table-wrap">${changes}</div>` +
    `<h2 style="margin-top:16px">Downstream impacts</h2><div class="table-wrap">${impacts}</div>` +
    `<h2 style="margin-top:16px">Replacement candidates</h2><div class="table-wrap">${replacements}</div>`;
  log("drift analysis complete");
}

/* ------------------------------- metrics ------------------------------- */
async function loadMetrics() {
  const [metrics, reports] = await Promise.all([
    api("/api/metrics"),
    api("/api/reports"),
  ]);
  const ours = metrics.civicflow || {};
  const base = metrics.baseline_exact_value_matching || {};
  const stats = [
    { label: "Benchmark scenarios", value: (metrics.benchmark || {}).scenarios || 0 },
    { label: "Ground-truth deps", value: (metrics.benchmark || {}).ground_truth_dependencies || 0 },
    { label: "CIVICFLOW F1", value: ours.f1 },
    { label: "CIVICFLOW precision", value: ours.precision },
    { label: "CIVICFLOW recall", value: ours.recall },
    { label: "Baseline F1", value: base.f1 },
  ];
  $("metricsBody").className = "";
  $("metricsBody").innerHTML =
    `<div class="stat-grid">` + stats.map((s) =>
      `<div class="stat"><div class="value">${esc(s.value)}</div><div class="label">${esc(s.label)}</div></div>`
    ).join("") + `</div>` +
    `<p class="muted">Replay: ${esc(JSON.stringify(metrics.replay || {}))}</p>` +
    `<p class="muted">Sessions recorded: ${esc((reports.sessions || []).length)} · drift reports: ${esc((reports.drift || []).length)} · replays: ${esc((reports.replays || []).length)}</p>` +
    `<pre class="log">${esc(JSON.stringify(metrics.per_scenario || {}, null, 2))}</pre>`;
}

/* ------------------------------ loading -------------------------------- */
async function loadAllForSession() {
  await Promise.all([
    loadOverview(),
    loadTraces(),
    loadEndpoints(),
    loadDependencies(),
    loadWorkflow(),
  ]);
}

async function discover() {
  state.baseUrl = $("baseUrl").value.trim() || state.baseUrl;
  const body = {
    base_url: state.baseUrl,
    headless: $("headless").checked,
    portal_path: $("portalPath").value.trim() || "/demo/portal.html?autorun=1",
  };
  log("POST /api/discover (launching Chromium)…");
  const result = await api("/api/discover", { method: "POST", body });
  state.session = result.session;
  log(`captured ${result.trace_count} traces · ${result.endpoint_count} endpoints · ${result.dependency_instances} dependency instances · graph ${result.graph_valid ? "valid" : "invalid"}`);
  await loadAllForSession();
}

/* ------------------------------- wiring -------------------------------- */
function activate(tab) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tab));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === "panel-" + tab));
}

document.getElementById("tabs").addEventListener("click", (event) => {
  const tab = event.target.closest(".tab");
  if (tab) activate(tab.dataset.tab);
});

document.querySelectorAll("[data-refresh]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const what = btn.dataset.refresh;
    try {
      if (what === "traces") await loadTraces();
      if (what === "endpoints") await loadEndpoints();
      if (what === "dependencies") await loadDependencies();
      if (what === "workflow") await loadWorkflow();
      if (what === "metrics") await loadMetrics();
      log(`refreshed ${what}`);
    } catch (err) {
      log(err.message);
    }
  });
});

$("discoverBtn").addEventListener("click", () => discover().catch((err) => log(err.message)));
$("generateBtn").addEventListener("click", () => generateClient().catch((err) => log(err.message)));
$("replayBtn").addEventListener("click", () => runReplay().catch((err) => log(err.message)));
$("driftBtn").addEventListener("click", () => analyseDrift().catch((err) => log(err.message)));

async function init() {
  const health = await checkHealth();
  if (!health) return;
  try {
    const latest = await api("/api/traces");
    if (latest.session) {
      state.session = latest.session;
      log(`restored session ${latest.session} (${latest.count} traces)`);
      await loadAllForSession();
    }
  } catch (err) {
    log(err.message);
  }
  try {
    await loadMetrics();
  } catch (err) {
    log(err.message);
  }
}

init();
