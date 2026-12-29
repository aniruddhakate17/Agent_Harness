"use strict";
const OUTCOMES = { refunded: ["Refunded", "good"], refused: ["Denied by rules", "bad"], answered: ["No refund", ""], declined: ["Declined by a person", "bad"], attention: ["Needs attention", "warn"] };
const STATES = { pending: ["Not started", ""], running: ["In progress", "live"], waiting: ["Waiting for approval", "warn"], approved: ["Approved", "live"] };
let shown = "", offline = false, state = null, picked = null; // picked: a group the person chose to look at

async function send(path, body = {}) {
  picked = null;
  try {
    const response = await fetch("/api/job" + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The request failed.");
    await load();
  } catch (error) { notice(error instanceof TypeError ? "The app is not running." : error.message); }
}
function notice(text) { $("notice").textContent = text; $("notice").hidden = !text; }
const minutes = (s) => (s < 60 ? "under a minute" : `about ${Math.round(s / 60)} min`);

function row(t) {
  const [label, tone] = t.status === "done" ? OUTCOMES[t.outcome] : STATES[t.status];
  const tr = el("tr"), last = t.log.at(-1)?.[1] || "";
  tr.append(el("td", "", String(t.id)), el("td", "", t.order_id), el("td", "wrap", t.request));
  const status = el("td");
  status.append(el("span", "tag " + tone, label));
  const result = el("td", "wrap", t.status === "running" ? (last.startsWith("Step") ? "Model is thinking…" : last || "Starting…") : t.summary);
  if (t.log.length) {
    const more = el("details"), list = el("ol");
    more.dataset.id = t.id;
    if (t.reply) more.append(el("p", "reply", t.reply));
    t.log.forEach(([source, title]) => list.append(el("li", "", `${source === "MODEL" ? "Model" : "Harness"}: ${title}`)));
    more.prepend(el("summary", "", `${t.reply ? "Reply and " : ""}${t.log.length} saved steps`));
    more.append(list);
    result.append(more);
  }
  tr.append(status, result, el("td", "", t.seconds ? Math.round(t.seconds) + "s" : "–"));
  return tr;
}
function render(data) {
  const { job, tasks: all, working } = data, newest = all.at(-1)?.batch || 1, tasks = all.filter((t) => t.batch === newest), group = `Group ${newest} of ${Math.ceil(data.total / 10)}`;
  const everyDone = all.filter((t) => t.status === "done"), done = tasks.filter((t) => t.status === "done"), waiting = tasks.filter((t) => t.status === "waiting");
  const left = tasks.filter((t) => ["pending", "running"].includes(t.status)), handled = tasks.length - left.length, timed = tasks.filter((t) => t.seconds && t.status !== "running");
  const each = timed.length ? timed.reduce((sum, t) => sum + t.seconds, 0) / timed.length : 0;
  const paid = everyDone.filter((t) => t.outcome === "refunded").reduce((sum, t) => sum + (t.amount || 0), 0);
  const current = tasks.find((t) => t.status === "running");
  let title = "Not started", detail = "The model works through ten requests, then you can start the next ten. It takes roughly a minute for each one on this computer.";
  if (job) {
    const count = `${group}: ${handled} of ${tasks.length} handled`;
    if (!left.length && !data.blocked) { title = data.next_size ? `Group ${newest} is finished` : `All ${all.length} requests are finished`; detail = "The harness checked it: every request has a result, and every refund is in the shop's records."; }
    else if (!left.length) { title = waiting.length ? "Only approvals are left" : "Finishing"; detail = `${count}. ${data.blocked}${data.next_size && waiting.length ? ` Then you can start the next ${data.next_size}.` : ""}`; }
    else if (job.status === "paused") { title = working ? "Pausing after this request" : "Paused"; detail = `${count}. Progress is saved.`; }
    else { title = current ? `Working on order ${current.order_id}` : "Starting the next request"; detail = `${count}.${each ? ` Time left: ${minutes(each * left.length)}.` : ""}`; }
  }
  $("state").textContent = title;
  $("detail").textContent = detail;
  notice(job?.message || "");
  $("bar").style.width = (tasks.length ? (handled / tasks.length) * 100 : 0) + "%";
  $("meter").setAttribute("aria-valuenow", handled);
  const button = $("main");
  const more = Boolean(job) && !left.length;
  button.hidden = more && !data.next_size;
  button.disabled = more && Boolean(data.blocked);
  button.textContent = more ? `Start next ${data.next_size}` : !job ? "Start job" : job.status === "paused" ? "Resume" : "Pause";
  button.onclick = () => send(more ? "/next" : !job ? "/start" : job.status === "paused" ? "/resume" : "/pause");
  $("clear").hidden = !job;
  const count = (outcome) => everyDone.filter((t) => t.outcome === outcome).length;
  const tiles = [[`${count("refunded")}`, `Refunded, ${usd(paid)} in total`], [count("refused"), "Denied by rules"], [waiting.length, "Waiting for approval"], [count("answered") + count("declined") + count("attention"), "Other results"], [job?.restarts || 0, "App restarts survived"]];
  $("tiles").replaceChildren(...tiles.map(([n, text]) => { const box = el("div"); box.append(el("strong", "", String(n)), document.createTextNode(text)); return box; }));
  $("approvals").hidden = !waiting.length;
  $("queue").replaceChildren(...waiting.map((t) => {
    const box = el("div", "ask"), yes = el("button", "primary", "Approve"), no = el("button", "", "Deny");
    yes.onclick = () => send(`/tasks/${t.id}/decision`, { approved: true });
    no.onclick = () => send(`/tasks/${t.id}/decision`, { approved: false });
    yes.setAttribute("aria-label", `Approve order ${t.order_id}`); no.setAttribute("aria-label", `Deny order ${t.order_id}`);
    const text = el("p");
    text.append(el("strong", "", `${usd(t.amount)} on order ${t.order_id}. `), document.createTextNode(t.summary));
    box.append(text, yes, no);
    return box;
  }));
  const open = new Set([...document.querySelectorAll("#rows details[open]")].map((d) => d.dataset.id));
  const view = picked || newest;
  $("batches").replaceChildren(...(newest > 1 ? Array.from({ length: newest }, (_, i) => {
    const b = el("button", "", `${i * 10 + 1}–${all.filter((t) => t.batch <= i + 1).length}`);
    b.setAttribute("aria-pressed", String(view === i + 1));
    b.onclick = () => { picked = i + 1 === newest ? null : i + 1; render(state); };
    return b;
  }) : []));
  $("rows").replaceChildren(...all.filter((t) => t.batch === view).map(row));
  document.querySelectorAll("#rows details").forEach((d) => { d.open = open.has(d.dataset.id); });
  if (!tasks.length) { const tr = el("tr"), td = el("td", "soft", "Press Start job to load the ten requests."); td.colSpan = 6; tr.append(td); $("rows").append(tr); }
}
async function load() {
  try {
    const response = await fetch("/api/job");
    if (!response.ok) throw new Error();
    const text = await response.text();
    if (text !== shown || offline) { shown = text; offline = false; render(state = JSON.parse(text)); }
  } catch {
    offline = true;
    notice("The app is not running, or needs a restart. Everything finished so far is saved. Start the app and this page will catch up.");
    $("state").textContent = "Disconnected";
  }
}
$("clear").onclick = () => { if (confirm("Delete this job's results and reset all shop data, including refunds and notes?")) send("/reset"); };
(async () => { for (;;) { await load(); await wait(1000); } })();
