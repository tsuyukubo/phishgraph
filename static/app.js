/* PhishGraph UI — plain JS, no dependencies. Force-directed canvas graphs. */
const $ = (s) => document.querySelector(s);
const api = (p, o) => fetch(p, o).then((r) => r.json());

const NODE_COLORS = {
  Email: "#f87171", Domain: "#c084fc", Url: "#38bdf8", Sender: "#2dd4bf",
  Attachment: "#fb923c", Brand: "#818cf8", Campaign: "#f472b6",
};

function nodeLabel(n) {
  const L = n.labels[0];
  if (L === "Email") return n.subject || n.id;
  if (L === "Domain") return n.name;
  if (L === "Url") return (n.url || "").replace(/^https?:\/\//, "").slice(0, 34);
  if (L === "Sender") return n.addr || n.display_name;
  if (L === "Attachment") return n.filename;
  if (L === "Brand") return n.name;
  if (L === "Campaign") return n.name;
  return n.id || "?";
}

function nodeColor(n) {
  if (n.labels.includes("Email")) {
    if (n.verdict === "Phishing") return "#ef4444";
    if (n.verdict === "Suspicious") return "#f59e0b";
    return "#22c55e";
  }
  return NODE_COLORS[n.labels[0]] || "#94a3b8";
}

/* ---- minimal force layout ---- */
function drawGraph(canvas, data, opts = {}) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  const showEdgeLabels = opts.edgeLabels !== false;
  const maxLabel = opts.maxLabel || 26;
  const labelOnly = opts.labelOnly || null;
  const byId = {};
  const nodes = data.nodes.map((n) => {
    const p = { ...n, x: W / 2 + (Math.random() - 0.5) * 300, y: H / 2 + (Math.random() - 0.5) * 200, vx: 0, vy: 0 };
    byId[n.element_id] = p;
    return p;
  });
  const edges = data.relationships.map((r) => ({ a: byId[r.from], b: byId[r.to], type: r.type })).filter((e) => e.a && e.b);
  let drag = null, raf = null, running = true;

  function step() {
    for (const n of nodes) { n.vx *= 0.85; n.vy *= 0.85; }
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = nodes[i], b = nodes[j];
      let dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy || 1;
      const f = Math.min(1600 / d2, 2);
      const d = Math.sqrt(d2);
      a.vx += (dx / d) * f; a.vy += (dy / d) * f;
      b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
    }
    for (const e of edges) {
      const dx = e.b.x - e.a.x, dy = e.b.y - e.a.y, d = Math.hypot(dx, dy) || 1;
      const f = (d - 110) * 0.02;
      e.a.vx += (dx / d) * f; e.a.vy += (dy / d) * f;
      e.b.vx -= (dx / d) * f; e.b.vy -= (dy / d) * f;
    }
    for (const n of nodes) {
      if (n !== drag) {
        n.vx += (W / 2 - n.x) * 0.0006; n.vy += (H / 2 - n.y) * 0.0006;
        n.x += n.vx; n.y += n.vy;
        n.x = Math.max(24, Math.min(W - 24, n.x)); n.y = Math.max(24, Math.min(H - 24, n.y));
      }
    }
    ctx.clearRect(0, 0, W, H);
    ctx.font = "10px system-ui";
    for (const e of edges) {
      ctx.strokeStyle = "#475569"; ctx.beginPath();
      ctx.moveTo(e.a.x, e.a.y); ctx.lineTo(e.b.x, e.b.y); ctx.stroke();
      if (showEdgeLabels) {
        const mx = (e.a.x + e.b.x) / 2, my = (e.a.y + e.b.y) / 2;
        ctx.fillStyle = "#64748b"; ctx.fillText(e.type, mx + 3, my - 3);
      }
    }
    for (const n of nodes) {
      ctx.fillStyle = nodeColor(n);
      ctx.beginPath(); ctx.arc(n.x, n.y, n.labels.includes("Email") ? 9 : 7, 0, 7); ctx.fill();
      if (!labelOnly || labelOnly.includes(n.labels[0])) {
        ctx.fillStyle = "#e2e8f0";
        ctx.fillText(nodeLabel(n).slice(0, maxLabel), n.x + 11, n.y + 3);
      }
    }
    if (running) raf = requestAnimationFrame(step);
  }
  function pos(ev) {
    const r = canvas.getBoundingClientRect();
    return { x: (ev.clientX - r.left) * (W / r.width), y: (ev.clientY - r.top) * (H / r.height) };
  }
  canvas.onmousedown = (ev) => {
    const p = pos(ev);
    drag = nodes.find((n) => Math.hypot(n.x - p.x, n.y - p.y) < 14) || null;
  };
  canvas.onmousemove = (ev) => { if (drag) { const p = pos(ev); drag.x = p.x; drag.y = p.y; drag.vx = drag.vy = 0; } };
  canvas.onmouseup = () => { drag = null; };
  step();
  return () => { running = false; cancelAnimationFrame(raf); };
}

/* ---- views ---- */
let stopGraph = null;
function showView(name) {
  document.querySelectorAll("nav button").forEach((x) => x.classList.toggle("active", x.dataset.view === name));
  document.querySelectorAll(".view").forEach((v) => v.classList.add("hidden"));
  $("#view-" + name).classList.remove("hidden");
  if (name === "graph") loadGraph();
  else if (stopGraph) { stopGraph(); stopGraph = null; }
  if (name === "cypher") runCypher();
}
async function route() {
  const h = (location.hash || "#inbox").slice(1);
  if (h.startsWith("email/")) {
    showView("inbox");
    await loadInbox();
    showDetail(h.slice(6));
    return;
  }
  const name = ["inbox", "campaigns", "graph", "cypher", "add"].includes(h) ? h : "inbox";
  showView(name);
}
document.querySelectorAll("nav button").forEach((b) => {
  b.onclick = () => { location.hash = b.dataset.view; };
});
window.addEventListener("hashchange", route);

async function loadStats() {
  const s = await api("/api/stats");
  $("#stats").innerHTML = `
    <div class="stat"><b>${s.emails}</b><span>emails</span></div>
    <div class="stat danger"><b>${s.phishing}</b><span>phishing</span></div>
    <div class="stat warn"><b>${s.suspicious}</b><span>suspicious</span></div>
    <div class="stat"><b>${s.campaigns}</b><span>campaigns</span></div>
    <div class="stat"><b>${s.nodes}</b><span>nodes</span></div>
    <div class="stat"><b>${s.relationships}</b><span>relationships</span></div>`;
}

async function loadInbox() {
  const emails = await api("/api/emails");
  $("#inbox tbody").innerHTML = emails.map((e) => `
    <tr data-id="${e.id}">
      <td><span class="score">${e.risk_score ?? "–"}</span>
        <span class="badge ${e.verdict === "Likely legitimate" ? "legit" : e.verdict}">${e.verdict}</span></td>
      <td>${esc(e.subject)}</td><td>${esc(e.sender_addr)}</td><td>${e.date}</td>
      <td>${(e.campaigns || []).map((c) => `<span class="camp-tag">${c}</span>`).join(" ")}</td>
    </tr>`).join("");
  document.querySelectorAll("#inbox tbody tr").forEach((tr) => {
    tr.onclick = () => showDetail(tr.dataset.id);
  });
}

function esc(s) { return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

async function showDetail(id) {
  const d = await api("/api/emails/" + id);
  if (location.hash !== "#email/" + id) history.replaceState(null, "", "#email/" + id);
  const el = $("#detail");
  el.classList.remove("hidden");
  el.innerHTML = `
    <h2>${esc(d.subject)}</h2>
    <p class="meta">From ${esc(d.sender_name)} &lt;${esc(d.sender_addr)}&gt; · ${d.date}
      · Score <b>${d.risk_score}</b> — <span class="badge ${d.verdict === "Likely legitimate" ? "legit" : d.verdict}">${d.verdict}</span>
      ${(d.campaigns || []).map((c) => `<span class="camp-tag">${esc(c)}</span>`).join(" ")}</p>
    <h3>Why this score</h3>
    <ul class="reasons">${(d.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
    <h3>Body</h3><p class="kv">${esc(d.body)}</p>
    <h3>Links</h3>
    <p class="kv">${(d.links || []).map((l) => `<code>${esc(l.url)}</code> → ${esc(l.domain)}`).join("<br>") || "—"}</p>
    <h3>Attachments</h3>
    <p class="kv">${(d.attachments || []).map((a) => `<code>${esc(a.filename)}</code> · sha256 ${esc(a.sha256.slice(0, 16))}…`).join("<br>") || "—"}</p>
    <h3>Evidence paths in the graph</h3>
    <p class="hint">Paths from this email to other emails through shared domains, URLs, and attachment hashes.</p>
    <canvas id="evidence-canvas" width="1000" height="300"></canvas>`;
  el.scrollIntoView({ behavior: "smooth", block: "nearest" });
  if (d.evidence && d.evidence.nodes.length > 1) drawGraph($("#evidence-canvas"), d.evidence);
  else $("#evidence-canvas").insertAdjacentHTML("afterend", "<p class='hint'>No shared infrastructure with other emails.</p>");
}

async function loadCampaigns() {
  const camps = await api("/api/campaigns");
  const emails = await api("/api/emails");
  const byId = Object.fromEntries(emails.map((e) => [e.id, e]));
  $("#campaign-list").innerHTML = camps.map((c) => `
    <div class="camp-card">
      <h2>${esc(c.name)}</h2>
      <p><b>${c.members.length} emails</b> · avg. risk score ${c.avg_score} · ${c.first_seen} → ${c.last_seen}</p>
      <p>Shared infrastructure: ${c.shared.map((s) => `<code>${esc(s)}</code>`).join(", ")}</p>
      <ul>${c.members.map((m) => `<li><b>${byId[m]?.risk_score ?? "?"} — ${esc(byId[m]?.subject || m)}</b><br><span>${esc(byId[m]?.sender_addr || "")}</span></li>`).join("")}</ul>
    </div>`).join("") || "<p>No campaigns detected.</p>";
}

async function loadGraph() {
  const g = await api("/api/graph");
  if (stopGraph) stopGraph();
  // Full graph: label only the nodes that carry the story (emails, campaigns,
  // brands) to keep 94 nodes readable.
  stopGraph = drawGraph($("#graph-canvas"), g, { edgeLabels: false, maxLabel: 18, labelOnly: ["Email", "Campaign", "Brand"] });
}

async function runCypher() {
  const q = $("#cypher-input").value;
  const box = $("#cypher-result");
  box.innerHTML = "<p class='hint'>Running…</p>";
  const res = await api("/api/cypher", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: q }) });
  if (res.error) { box.innerHTML = `<p class="error">${esc(res.error)}</p>`; return; }
  if (!res.rows.length) { box.innerHTML = "<p class='hint'>No rows.</p>"; return; }
  box.innerHTML = `<table><thead><tr>${res.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
    <tbody>${res.rows.map((r) => `<tr>${res.columns.map((c) => `<td>${esc(fmtCell(r[c]))}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

$("#cypher-run").onclick = runCypher;

function fmtCell(v) {
  if (v === null || v === undefined) return "";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

$("#add-form").onsubmit = async (ev) => {
  ev.preventDefault();
  const fd = new FormData(ev.target);
  const payload = Object.fromEntries(fd.entries());
  const box = $("#add-result");
  box.innerHTML = "<p class='hint'>Scoring…</p>";
  const res = await fetch("/api/emails", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const data = await res.json();
  if (!res.ok) { box.innerHTML = `<p class="error">${esc(data.error)}</p>`; return; }
  box.innerHTML = `<div class="detail"><h2>Verdict: ${data.verdict} (${data.score}/100)</h2>
    <ul class="reasons">${data.reasons.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
    ${data.campaigns.length ? `<p>Linked to campaign: ${data.campaigns.join(", ")}</p>` : "<p>Not linked to any known campaign.</p>"}</div>`;
  loadStats(); loadInbox(); loadCampaigns();
};

loadStats(); loadInbox(); loadCampaigns(); route();
