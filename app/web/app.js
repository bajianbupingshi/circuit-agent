/* circuit-agent Web UI：vanilla JS + fetch + EventSource（零构建） */
"use strict";

const $ = (sel) => document.querySelector(sel);
const TERMINAL = new Set(["done", "failed", "cancelled"]);

let currentTask = null;   // 当前详情任务 id
let eventSource = null;   // SSE 连接
let detailTimer = null;   // 终态前轮询兜底

/* ---------------------------------------------------------------- 视图切换 */
function showView(name) {
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === name));
  $("#view-" + name).classList.add("active");
  if (name === "tasks") loadTasks();
  if (name === "eval") loadScenarios();
}
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => showView(t.dataset.view)));

/* ---------------------------------------------------------------- 健康检查 */
async function checkHealth() {
  try {
    const r = await fetch("/healthz");
    const body = await r.json();
    const dot = $("#health-dot");
    dot.className = "dot " + (body.status === "ok" ? "ok" : "bad");
    dot.title = JSON.stringify(body.checks);
  } catch { $("#health-dot").className = "dot bad"; }
}

/* ---------------------------------------------------------------- 任务列表 */
async function loadTasks() {
  const tasks = await (await fetch("/api/tasks")).json();
  const tbody = $("#task-table tbody");
  tbody.innerHTML = "";
  $("#task-empty").hidden = tasks.length > 0;
  for (const t of tasks) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="mono">${t.id}</td>
      <td>${escapeHtml(t.user_request).slice(0, 60)}</td>
      <td><span class="badge ${t.status}">${statusText(t.status)}</span></td>
      <td>${t.created_at || ""}</td>
      <td>${t.finished_at || ""}</td>`;
    tr.addEventListener("click", () => showTask(t.id));
    tbody.appendChild(tr);
  }
}

$("#task-example").addEventListener("change", (e) => {
  if (e.target.value) $("#task-request").value = e.target.value;
});
$("#task-submit").addEventListener("click", async () => {
  const request = $("#task-request").value.trim();
  if (!request) return alert("请输入任务描述");
  const r = await fetch("/api/tasks", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ request }),
  });
  if (!r.ok) return alert("提交失败: " + r.status);
  $("#task-request").value = "";
  const { id } = await r.json();
  showTask(id);
});

/* ---------------------------------------------------------------- 任务详情 */
async function showTask(taskId) {
  currentTask = taskId;
  showView("detail");
  $("#event-stream").textContent = "";
  $("#result-card").hidden = true;
  $("#approval-panel").hidden = true;
  openSSE(taskId);
  await refreshDetail();
}

async function refreshDetail() {
  if (!currentTask) return;
  const r = await fetch("/api/tasks/" + currentTask);
  if (!r.ok) return;
  const task = await r.json();
  renderDetail(task);
  if (TERMINAL.has(task.status)) {
    closeSSE();
    clearTimeout(detailTimer);
  } else {
    clearTimeout(detailTimer);
    detailTimer = setTimeout(refreshDetail, 3000); // SSE 断线兜底轮询
  }
}

function renderDetail(task) {
  $("#detail-title").textContent = "任务 " + task.id;
  $("#detail-request").textContent = task.user_request;
  const badge = $("#detail-status");
  badge.className = "badge " + task.status;
  badge.textContent = statusText(task.status);

  $("#approval-panel").hidden = task.status !== "waiting_approval";

  const tl = $("#step-timeline");
  tl.innerHTML = "";
  for (const s of task.steps || []) {
    const li = document.createElement("li");
    li.className = s.status;
    const out = s.output !== null && s.output !== undefined
      ? `<div class="step-out">${escapeHtml(typeof s.output === "string" ? s.output : JSON.stringify(s.output))}</div>` : "";
    li.innerHTML = `
      <div class="step-name">${escapeHtml(s.name)}</div>
      <div class="step-meta">#${s.seq} · ${s.status}${s.error ? " · " + escapeHtml(s.error) : ""}</div>
      ${out}`;
    tl.appendChild(li);
  }

  if (TERMINAL.has(task.status)) renderResult(task);
}

function renderResult(task) {
  const card = $("#result-card");
  const body = $("#result-body");
  card.hidden = false;
  if (task.status === "done" && task.result_json) {
    const result = JSON.parse(task.result_json);
    const steps = result.steps.map((s) =>
      `<li>${escapeHtml(s.name)} — <span class="result-ok">${s.status}</span></li>`).join("");
    body.innerHTML = `<p class="result-ok">任务完成</p><ol>${steps}</ol>`;
  } else {
    body.innerHTML = `<p class="result-err">任务未完成（${statusText(task.status)}）</p>
      <pre>${escapeHtml(task.error || "")}</pre>`;
  }
}

/* 审批按钮 */
$("#btn-approve").addEventListener("click", async () => {
  const r = await fetch(`/api/tasks/${currentTask}/approve`, { method: "POST" });
  if (!r.ok) alert("审批失败：任务不在等待审批状态");
  refreshDetail();
});
$("#btn-reject").addEventListener("click", async () => {
  const reason = $("#reject-reason").value.trim();
  const r = await fetch(`/api/tasks/${currentTask}/reject`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reason }),
  });
  if (!r.ok) alert("驳回失败：任务不在等待审批状态");
  refreshDetail();
});

/* ---------------------------------------------------------------- SSE */
function openSSE(taskId) {
  closeSSE();
  eventSource = new EventSource(`/api/tasks/${taskId}/events`);
  for (const type of ["plan", "step_start", "step_end", "approval_required",
    "approval_decided", "task_done", "task_failed", "task_cancelled"]) {
    eventSource.addEventListener(type, (e) => onEvent(JSON.parse(e.data)));
  }
  eventSource.onerror = () => { /* 轮询兜底会拉取最新状态 */ };
}

function closeSSE() {
  if (eventSource) { eventSource.close(); eventSource = null; }
}

function onEvent(ev) {
  const pre = $("#event-stream");
  const line = document.createElement("div");
  line.innerHTML = `<span class="ev-ts">${ev.ts || ""}</span> <span class="ev-type">${ev.type}</span> ${escapeHtml(summarizeEvent(ev))}`;
  pre.appendChild(line);
  pre.scrollTop = pre.scrollHeight;
  if (["step_start", "step_end", "approval_required", "approval_decided"].includes(ev.type)) refreshDetail();
  if (ev.type.startsWith("task_")) { refreshDetail(); }
}

function summarizeEvent(ev) {
  const { type, ts, ...rest } = ev;
  const text = JSON.stringify(rest);
  return text.length > 300 ? text.slice(0, 300) + "…" : text;
}

/* ---------------------------------------------------------------- 评估 */
async function loadScenarios() {
  const rows = await (await fetch("/api/scenarios")).json();
  const tbody = $("#scenario-table tbody");
  tbody.innerHTML = "";
  for (const s of rows) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${escapeHtml(s.name)}</td>
      <td class="mono">${s.analysis}</td>
      <td>${s.corner}</td>
      <td class="mono">${escapeHtml(JSON.stringify(s.spec))}</td>
      <td class="mono">${escapeHtml(JSON.stringify(s.theory))}</td>`;
    tbody.appendChild(tr);
  }
}

$("#eval-run").addEventListener("click", runEval);

async function runEval() {
  const btn = $("#eval-run");
  btn.disabled = true;
  btn.textContent = "回归运行中…";
  $("#eval-result-card").hidden = false;
  $("#eval-result-title").textContent = "回归结果";
  $("#eval-result-body").innerHTML = '<p class="hint">运行中，请稍候（每场景含真实 ngspice 仿真）…</p>';
  try {
    const r = await fetch("/api/eval/runs", { method: "POST" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const { id } = await r.json();
    pollEval(id);
  } catch (e) {
    $("#eval-result-body").innerHTML = `<p class="result-err">回归触发失败：${e.message}</p>`;
    btn.disabled = false;
    btn.textContent = "跑回归";
  }
}

async function pollEval(runId) {
  for (;;) {
    const r = await fetch("/api/eval/runs/" + runId);
    if (r.ok) {
      const run = await r.json();
      if (run.finished_at) return renderEval(run);
    }
    await new Promise((res) => setTimeout(res, 2000));
  }
}

function renderEval(run) {
  $("#eval-run").disabled = false;
  $("#eval-run").textContent = "跑回归";
  const results = typeof run.results === "string" ? JSON.parse(run.results) : run.results;
  const rows = results.map((x) => `
    <tr>
      <td>${escapeHtml(x.name)}</td>
      <td>${x.rc}</td>
      <td>${x.error_count}</td>
      <td class="${x.spec_pass ? "verdict-pass" : "verdict-fail"}">${x.spec_pass ? "PASS" : "FAIL"}</td>
      <td class="mono">${escapeHtml(JSON.stringify(x.meas || {}))}</td>
    </tr>`).join("");
  $("#eval-result-title").textContent = `回归结果 · ${new Date(run.started_at).toLocaleString()}`;
  $("#eval-result-body").innerHTML = `
    <table><thead><tr><th>场景</th><th>rc</th><th>errors</th><th>判定</th><th>测量值</th></tr></thead>
    <tbody>${rows}</tbody></table>
    ${run.report_path ? `<p class="hint">完整报告：${escapeHtml(run.report_path)}</p>` : ""}`;
}

/* ---------------------------------------------------------------- utils */
function statusText(s) {
  return { pending: "待运行", running: "运行中", waiting_approval: "等待审批",
    done: "完成", failed: "失败", cancelled: "已取消" }[s] || s;
}
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

/* ---------------------------------------------------------------- 启动 */
checkHealth();
setInterval(checkHealth, 30000);
loadTasks();
