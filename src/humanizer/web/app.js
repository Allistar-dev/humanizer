"use strict";

const $ = (id) => document.getElementById(id);
const state = { health: null };

function el(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") node.className = v;
    else node.setAttribute(k, v);
  }
  for (const kid of kids) node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return node;
}

function say(text, isError) {
  const m = $("msg");
  m.textContent = text || "";
  m.className = "msg" + (isError ? " err" : "");
}

function headers() {
  const h = { "Content-Type": "application/json" };
  const t = $("token").value.trim();
  if (t) h["Authorization"] = "Bearer " + t;
  return h;
}

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: headers(), body: JSON.stringify(body) } : { headers: headers() });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Request failed (" + res.status + ")");
  return data;
}

function fillSelect(sel, values, labels) {
  sel.replaceChildren(...values.map((v) => el("option", { value: v }, labels[v] || v)));
}

function wordCount(s) {
  const m = s.trim().match(/\S+/g);
  return m ? m.length : 0;
}

function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== "tab-" + name));
}

function busy(on) {
  ["btnScan", "btnFind", "btnRun"].forEach((id) => ($(id).disabled = on));
}

function pill(text, cls) {
  return el("span", { class: "pill " + (cls || "") }, text);
}

async function loadHealth() {
  try {
    const h = await api("/api/health");
    state.health = h;
    const labels = {
      auto: "Detect automatically", heroic_fantasy: "Heroic fantasy", storytelling: "Storytelling",
      screenplay: "Screenplay", general: "General prose", default: "Default", plain: "Plain storytelling",
      lyrical: "Lyrical", light: "Light", medium: "Medium", heavy: "Heavy",
    };
    fillSelect($("mode"), ["auto", ...h.modes], labels);
    fillSelect($("profile"), h.profiles, labels);
    fillSelect($("strength"), h.strengths, labels);
    $("strength").value = "medium";
    $("tokenRow").classList.toggle("hidden", !h.auth_required);
    $("dry").checked = !h.llm_ready;
    const s = $("status");
    s.replaceChildren(
      pill(h.bank.documents + " texts, " + h.bank.passages.toLocaleString() + " passages", h.bank.documents ? "ok" : "off"),
      pill(h.llm_ready ? "Claude ready (" + h.model + ")" : "No API key: prompt-only mode", h.llm_ready ? "ok" : "off")
    );
  } catch (e) {
    say(e.message, true);
  }
}

function renderMarked(text, findings) {
  const box = $("marked");
  box.replaceChildren();
  let pos = 0;
  const sorted = [...findings].sort((a, b) => a.start - b.start);
  for (const f of sorted) {
    if (f.start < pos) continue;
    box.append(text.slice(pos, f.start));
    const m = el("mark", { title: f.category + ": " + f.hint }, text.slice(f.start, f.end));
    box.append(m);
    pos = f.end;
  }
  box.append(text.slice(pos));
}

function renderTells(text, report) {
  $("tellSummary").textContent = "Scanner style score " + report.score + " out of 100. Higher means more machine-like. This is a style aid, not an AI detector.";
  renderMarked(text, report.findings || []);
  const list = $("tellList");
  list.replaceChildren();
  for (const a of report.advice) {
    list.append(el("li", { class: a.category === "mild_word" || a.category === "stock_name" ? "warn" : "fail" },
      a.category.replace(/_/g, " ") + " x" + a.count + ": " + a.examples.slice(0, 3).join(" | ") + ". " + a.hint));
  }
  for (const n of report.structural_notes || []) list.append(el("li", { class: "warn" }, n));
  if (!list.children.length) list.append(el("li", { class: "ok" }, "No strong tells found."));
}

function renderMeasure(cmp) {
  const box = $("measureBox");
  box.replaceChildren();
  if (!cmp || !cmp.rows.length) { box.append(el("p", { class: "hint" }, "No exemplar measurements yet. Build the bank first.")); return; }
  const table = el("table", {});
  table.append(el("thead", {}, el("tr", {}, el("th", {}, "Measure"), el("th", {}, "Input"), el("th", {}, "Exemplars"), el("th", {}, "Aim"))));
  const body = el("tbody", {});
  for (const r of cmp.rows) {
    body.append(el("tr", {}, el("td", {}, r.label), el("td", { class: "num" }, r.input), el("td", { class: "num" }, r.exemplars), el("td", { class: "num" }, r.aim)));
  }
  table.append(body);
  box.append(table);
  if (cmp.advice.length) {
    box.append(el("h3", {}, "Where the input differs most"));
    box.append(el("ul", {}, ...cmp.advice.map((a) => el("li", {}, a))));
  }
}

function renderExemplars(hits) {
  const box = $("exBox");
  box.replaceChildren();
  if (!hits.length) { box.append(el("p", { class: "hint" }, "No exemplars found. Run the setup command to build the bank.")); return; }
  for (const h of hits) {
    box.append(el("div", { class: "card" },
      el("div", { class: "meta" }, h.title + ", " + h.author + " | " + h.genre + " | overlap " + Math.round(h.lexical_overlap * 100) + "% | " + (h.matched_terms || []).slice(0, 8).join(", ")),
      el("p", {}, h.preview)));
  }
}

function renderResult(res) {
  const row = $("scoreRow");
  row.replaceChildren();
  row.classList.remove("hidden");
  row.append(el("div", { class: "score" }, el("b", {}, res.before.score), el("small", {}, "tell score before")));
  if (res.after) row.append(el("div", { class: "score" }, el("b", {}, res.after.score), el("small", {}, "tell score after")));
  row.append(el("div", { class: "score" }, el("b", {}, res.mode.replace("_", " ")), el("small", {}, "mode used")));
  $("output").value = res.output || "";
  const list = $("checkList");
  list.replaceChildren();
  for (const c of res.checks || []) {
    list.append(el("li", { class: c.ok ? "ok" : c.severity === "warn" ? "warn" : "fail" }, c.name.replace(/_/g, " ") + (c.ok ? "" : ": " + c.detail)));
  }
  if (res.status === "prompt_only") {
    $("output").value = "Prompt-only mode. Open the Prompt tab and paste both parts into Claude.";
  }
  renderMeasure(res.comparison);
  renderExemplars(res.exemplars || []);
  if (res.prompt) {
    $("pSystem").textContent = res.prompt.system;
    $("pUser").textContent = res.prompt.user;
  }
}

async function guarded(fn) {
  const text = $("text").value;
  if (!text.trim()) { say("Paste some text first.", true); return; }
  busy(true);
  say("Working...");
  try { await fn(text); say(""); } catch (e) { say(e.message, true); } finally { busy(false); }
}

$("btnScan").onclick = () => guarded(async (text) => {
  const a = await api("/api/analyze", { text });
  renderTells(text, a.tells);
  showTab("tells");
});

$("btnFind").onclick = () => guarded(async (text) => {
  const r = await api("/api/exemplars", { text, mode: $("mode").value, k: Math.max(1, Number($("k").value) || 5) });
  renderExemplars(r.hits);
  showTab("exemplars");
});

$("btnRun").onclick = () => guarded(async (text) => {
  const dry = $("dry").checked;
  const res = await api("/api/humanize", {
    text, mode: $("mode").value, profile: $("profile").value, strength: $("strength").value,
    k: Number($("k").value) || 0, dry_run: dry, rename_stock_names: $("rename").checked, include_prompt: true,
  });
  renderResult(res);
  const a = await api("/api/analyze", { text });
  renderTells(text, a.tells);
  showTab(res.status === "prompt_only" ? "prompt" : "result");
});

function copy(id, isValue) {
  const node = $(id);
  navigator.clipboard.writeText(isValue ? node.value : node.textContent).then(() => say("Copied."), () => say("Copy failed.", true));
}
$("copyOut").onclick = () => copy("output", true);
$("copySys").onclick = () => copy("pSystem");
$("copyUser").onclick = () => copy("pUser");
$("text").addEventListener("input", () => { $("count").textContent = wordCount($("text").value).toLocaleString() + " words"; });
document.querySelectorAll(".tabs button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

loadHealth();
