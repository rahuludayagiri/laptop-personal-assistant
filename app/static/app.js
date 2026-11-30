const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const api = async (url, opt) => (await fetch(url, opt)).json();
const post = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

const feed = $("#feed"), input = $("#input"), sendBtn = $("#send"), micBtn = $("#mic");
const SUGGESTIONS = [
  "Open notepad", "What time is it?", "Remind me to stretch in 20 minutes", "Add task submit mini project report",
  "Create file ideas.txt with launch plan notes", "Summarize file report.pdf", "Show system status",
  "Use ChatGPT to write a poem about rain, then ask Gemini to critique it",
];
$("#suggest").innerHTML = SUGGESTIONS.map((s) => `<button>${esc(s)}</button>`).join("");
$("#suggest").onclick = (e) => { if (e.target.tagName === "BUTTON") send(e.target.textContent); };

/* ---------- chat + jobs ---------- */
function addUser(text) {
  $("#empty")?.remove();
  const d = document.createElement("div"); d.className = "msg user"; d.textContent = text;
  feed.append(d); feed.scrollTop = feed.scrollHeight;
}
const LABEL = { planning: "Planning", running: "Working", awaiting_confirmation: "Needs your OK", done: "Done", error: "Failed", cancelled: "Cancelled" };

function renderJob(card, j) {
  const steps = j.steps.map((s) => {
    const args = Object.entries(s.resolved || s.args).map(([k, v]) => `${k}: ${String(v).slice(0, 90)}`).join(" | ");
    return `<div class="step ${s.status}"><span class="dot"></span><div><div class="tname">${esc(s.tool)}</div>
      <div class="targs">${esc(args)}</div>${s.output ? `<pre class="out">${esc(s.output)}</pre>` : ""}</div></div>`;
  }).join("");
  const gate = j.status === "awaiting_confirmation"
    ? `<div class="gate"><div><b>Please confirm:</b> ${esc(j.pending)}</div><div>
       <button class="btn yes" data-a="1">Allow</button> <button class="btn no" data-a="0">Cancel</button></div></div>` : "";
  card.innerHTML = `<div class="jhead"><span>${j.source ? "Planned by " + esc(j.source) : "Understanding your command..."}</span>
    <span class="state ${j.status}">${LABEL[j.status] || j.status}</span></div>${steps}${gate}`;
  card.querySelectorAll(".gate button").forEach((b) => b.onclick = async () => {
    await post("/api/confirm", { job_id: j.id, approve: b.dataset.a === "1" }); poll(card, j.id);
  });
  feed.scrollTop = feed.scrollHeight;
}

async function poll(card, id) {
  for (;;) {
    const j = await api("/api/job/" + id);
    renderJob(card, j);
    if (["done", "error", "cancelled"].includes(j.status)) { speak(j.status === "done" ? j.reply : j.reply); refreshPanels(); return; }
    if (j.status === "awaiting_confirmation") { speak("I need your permission to continue."); return; }
    await new Promise((r) => setTimeout(r, 600));
  }
}

async function send(text) {
  text = (text || input.value).trim();
  if (!text) return;
  input.value = ""; sendBtn.disabled = true;
  addUser(text);
  const card = document.createElement("div"); card.className = "job"; card.innerHTML = '<div class="jhead"><span>Understanding your command...</span></div>';
  feed.append(card);
  try { const { job_id } = await post("/api/command", { text }); await poll(card, job_id); }
  catch (e) { card.innerHTML = `<div class="jhead"><span>Could not reach the assistant</span><span class="state error">Failed</span></div>`; }
  sendBtn.disabled = false; input.focus();
}
sendBtn.onclick = () => send();
input.onkeydown = (e) => { if (e.key === "Enter") send(); };

/* ---------- voice: recognition + speech ---------- */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null, listening = false, hands = false;
const langSel = $("#lang");
langSel.value = localStorage.getItem("lang") || "en-IN";
langSel.onchange = () => { localStorage.setItem("lang", langSel.value); if (listening) { stopVoice(); setTimeout(startVoice, 300); } };

function setLive(on) { micBtn.classList.toggle("on", on); $("#orbBig")?.classList.toggle("live", on); $("#interim").hidden = !on; }

function startVoice() {
  if (!SR) { toast("Voice not supported", "Use Google Chrome or Microsoft Edge for voice recognition."); return; }
  speechSynthesis.cancel();
  rec = new SR(); rec.lang = langSel.value; rec.interimResults = true; rec.continuous = hands;
  rec.onstart = () => { listening = true; setLive(true); $("#interim").textContent = hands ? 'Listening for "Nova ..."' : "Listening..."; };
  rec.onresult = (ev) => {
    let interim = "", final = "";
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      const t = ev.results[i][0].transcript;
      ev.results[i].isFinal ? (final += t) : (interim += t);
    }
    $("#interim").textContent = interim || final;
    if (!final) return;
    let cmd = final.trim();
    if (hands) {
      const m = cmd.match(/^(?:hey\s+)?nova[\s,.:-]*(.*)$/i);
      if (!m || !m[1]) return;
      cmd = m[1];
    }
    input.value = cmd; send(cmd);
  };
  rec.onerror = (e) => { if (e.error === "not-allowed") { toast("Microphone blocked", "Allow microphone access in the browser address bar."); hands = false; $("#handsFree").checked = false; } };
  rec.onend = () => { listening = false; setLive(false); if (hands) setTimeout(startVoice, 250); };
  rec.start();
}
function stopVoice() { const h = hands; hands = false; rec && rec.stop(); hands = h; }
micBtn.onclick = () => { if (listening) { hands = false; $("#handsFree").checked = false; rec.stop(); } else startVoice(); };
$("#handsFree").onchange = (e) => { hands = e.target.checked; if (hands) { if (listening) rec.stop(); else startVoice(); } else if (listening) rec.stop(); };

function speak(text) {
  if (!$("#speakToggle").checked || !text || !window.speechSynthesis) return;
  const clean = String(text).replace(/\s+/g, " ").slice(0, 280);
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(clean); u.lang = langSel.value; speechSynthesis.speak(u);
}

/* ---------- side panels ---------- */
document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => {
  document.querySelectorAll(".tabs button,.pane").forEach((x) => x.classList.remove("on"));
  b.classList.add("on"); $("#tab-" + b.dataset.tab).classList.add("on");
});
const fmt = (ts) => new Date(ts * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

async function refreshPanels() {
  const [t, r, h] = await Promise.all([api("/api/tasks"), api("/api/reminders"), api("/api/history")]);
  $("#taskList").innerHTML = t.map((x) => `<li class="${x.done ? "done" : ""}"><input type="checkbox" ${x.done ? "checked" : ""} data-t="${x.id}"><span>${esc(x.text)}</span><button class="x" data-d="${x.id}" aria-label="Delete task">&times;</button></li>`).join("") || '<div class="none">No tasks yet. Say "add task ..." or type above.</div>';
  $("#remList").innerHTML = r.map((x) => `<li><span>${esc(x.text)}<small>${fmt(x.due)}</small></span><button class="x" data-r="${x.id}" aria-label="Delete reminder">&times;</button></li>`).join("") || '<div class="none">No upcoming reminders. Try "remind me to call mom at 6 pm".</div>';
  $("#histList").innerHTML = h.map((x) => `<li><span>${esc(x.command)}<small>${esc(x.status)} - ${fmt(x.ts)}</small></span><button class="x" data-h="${esc(x.command)}" title="Run again" aria-label="Run again">&#8635;</button></li>`).join("") || '<div class="none">Your commands will appear here.</div>';
}
$("#taskList").onclick = async (e) => {
  if (e.target.dataset.t) await post(`/api/tasks/${e.target.dataset.t}/toggle`, {});
  if (e.target.dataset.d) await fetch(`/api/tasks/${e.target.dataset.d}`, { method: "DELETE" });
  refreshPanels();
};
$("#remList").onclick = async (e) => { if (e.target.dataset.r) { await fetch(`/api/reminders/${e.target.dataset.r}`, { method: "DELETE" }); refreshPanels(); } };
$("#histList").onclick = (e) => { if (e.target.dataset.h) send(e.target.dataset.h); };
const addTask = async () => { const v = $("#taskIn").value.trim(); if (v) { await post("/api/tasks", { text: v }); $("#taskIn").value = ""; refreshPanels(); } };
$("#taskAdd").onclick = addTask; $("#taskIn").onkeydown = (e) => e.key === "Enter" && addTask();

/* ---------- status + notifications ---------- */
function toast(title, text) {
  const d = document.createElement("div"); d.className = "toast"; d.innerHTML = `<b>${esc(title)}</b>${esc(text)}`;
  $("#toasts").append(d); setTimeout(() => d.remove(), 9000);
}
async function status() {
  try {
    const s = await api("/api/status");
    $("#llmChip").classList.toggle("ok", s.llm);
    $("#llmChip b").textContent = s.llm ? `${s.model} online` : "Local model offline (rule mode)";
    $("#foot").textContent = "Workspace: " + s.workspace;
  } catch { $("#llmChip").classList.remove("ok"); }
}
async function notes() {
  try { for (const n of await api("/api/notifications")) { toast(n.title, n.text); speak("Reminder. " + n.text); refreshPanels(); } } catch {}
}
status(); refreshPanels(); setInterval(status, 10000); setInterval(notes, 4000);
