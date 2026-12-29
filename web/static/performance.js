"use strict";
const PARTS = [["load_seconds", "Loading the model", "--s1"], ["prompt_seconds", "Reading the prompt", "--s2"], ["output_seconds", "Writing the answer", "--s3"]];
const SHOWN = 40, HEIGHT = 250, PAD = { left: 44, right: 48, top: 18, bottom: 26 };
const READER_TOKENS_PER_SECOND = 238 / 60 / 0.75, POLL_MS = 3000;
let data = null, lastDrawn = "";
const load = [];

function quantile(values, q) {
  if (!values.length) return null;
  const v = [...values].sort((a, b) => a - b), at = (v.length - 1) * q, low = Math.floor(at);
  return v[low] + (v[Math.ceil(at)] - v[low]) * (at - low);
}
const fixed = (v, unit = "") => (v === null ? "–" : v.toFixed(1) + unit);
const speed = (c) => (c.output_seconds > 0 ? c.output_tokens / c.output_seconds : null);
const speeds = (calls) => calls.map(speed).filter((v) => v !== null);
const total = (c) => PARTS.reduce((t, [k]) => t + (c[k] || 0), 0);
const clock = (t) => new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
function legend(box, items) {
  box.replaceChildren(...items.map(([name, color]) => {
    const item = el("span"), key = el("i", "key");
    key.style.background = `var(${color})`;
    item.append(key, document.createTextNode(name));
    return item;
  }));
}

// Shared frame: grid, axis, and one tooltip that follows the pointer or the arrow keys.
function chart(box, items, { max, label, left = "Older", right = "Newest", whole = false, empty, title, rows, draw }) {
  if (!items.length) { box.replaceChildren(el("p", "empty", empty || "No successful calls in this period. Run a scenario on the Demo page to record some.")); return; }
  const width = Math.max(260, box.clientWidth), slot = (width - PAD.left - PAD.right) / items.length;
  const rough = max / 4, power = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(whole ? 1 : 0, [1, 2, 5, 10].map((m) => m * power).find((s) => s >= rough * .999));
  const top = step * Math.ceil(max / step - 1e-9), bottom = HEIGHT - PAD.bottom;
  const x = (i) => PAD.left + slot * (i + 0.5), y = (v) => bottom - (v / top) * (bottom - PAD.top);
  const root = svg("svg", { height: HEIGHT, viewBox: `0 0 ${width} ${HEIGHT}`, role: "img", tabindex: 0, "aria-label": label });
  for (let i = 0; i * step <= top * 1.001; i++) {
    root.append(svg("line", { class: "grid", x1: PAD.left, x2: width - PAD.right, y1: y(i * step), y2: y(i * step) }),
      svg("text", { x: PAD.left - 9, y: y(i * step) + 4, "text-anchor": "end" }, String(Number((i * step).toFixed(2)))));
  }
  root.append(svg("text", { x: PAD.left, y: HEIGHT - 5 }, left), svg("text", { x: width - PAD.right, y: HEIGHT - 5, "text-anchor": "end" }, right));
  const cross = svg("line", { class: "cross", y1: PAD.top, y2: bottom, visibility: "hidden" });
  root.append(cross);
  draw(root, x, y, slot, width);
  const tip = el("div", "tip"), hadFocus = box.contains(document.activeElement), resume = box.at;
  tip.hidden = true;
  let at = items.length - 1;
  const show = (i) => {
    box.at = at = Math.min(items.length - 1, Math.max(0, i));
    cross.setAttribute("x1", x(at)); cross.setAttribute("x2", x(at)); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(el("div", "", title(items[at])));
    for (const [value, name, color] of rows(items[at])) {
      const row = el("div");
      if (color) { const key = el("i", "key"); key.style.background = `var(${color})`; row.append(key); }
      row.append(el("strong", "", value), document.createTextNode(name));
      tip.append(row);
    }
    tip.hidden = false;
    const w = tip.offsetWidth;
    tip.style.left = Math.max(0, x(at) + 14 + w > width ? x(at) - w - 14 : x(at) + 14) + "px";
  };
  const hide = () => { box.at = null; tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
  root.onpointermove = (e) => show(Math.floor((e.clientX - root.getBoundingClientRect().left - PAD.left) / slot));
  root.onpointerleave = hide; root.onblur = hide; root.onfocus = () => show(at);
  root.onkeydown = (e) => { const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (d) { e.preventDefault(); show(at + d); } };
  box.replaceChildren(root, tip);
  if (resume !== null && resume !== undefined) { at = Math.min(resume, items.length - 1); hadFocus ? root.focus() : show(at); }
}
function column(x, w, low, high, color, rounded) {
  const h = low - high, r = rounded ? Math.min(4, h, w / 2) : 0, l = x - w / 2;
  return svg("path", { fill: `var(${color})`, d: `M${l},${low}V${high + r}q0,${-r} ${r},${-r}H${l + w - r}q${r},0 ${r},${r}V${low}Z` });
}
function line(root, x, y, values, color) {
  root.append(svg("polyline", { fill: "none", stroke: `var(${color})`, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round", points: values.map((v, i) => `${x(i)},${y(v)}`).join(" ") }));
  const end = values.length - 1;
  root.append(svg("circle", { cx: x(end), cy: y(values[end]), r: 5, fill: `var(${color})`, stroke: "var(--panel)", "stroke-width": 2 }));
}
function drawTimes(calls) {
  chart($("time-plot"), calls, {
    max: Math.max(0.1, ...calls.map(total)), label: "Stacked columns of seconds per call. The table below has the same values.",
    title: (c) => clock(c.time), rows: (c) => [[c.seconds.toFixed(1) + "s", "total"], ...PARTS.map(([k, name, color]) => [(c[k] || 0).toFixed(1) + "s", name, color])],
    draw: (root, x, y, slot) => calls.forEach((c, i) => {
      const parts = PARTS.filter(([k]) => c[k] > 0);
      let sum = 0;
      parts.forEach(([k, , color], n) => {
        const last = n === parts.length - 1, low = y(sum), high = y(sum += c[k]) + (last ? 0 : 2); // 2px gap between segments
        if (low > high) root.append(column(x(i), Math.min(24, Math.max(2, slot - 2)), low, high, color, last));
      });
    }),
  });
}
function drawSpeed(calls) {
  const usable = calls.filter((c) => speed(c) !== null), values = usable.map(speed), middle = quantile(values, .5);
  $("speed-key").textContent = middle === null ? "" : `Dashed line: median, ${middle.toFixed(1)}`;
  chart($("speed-plot"), usable, {
    max: Math.max(1, ...values), label: "Line of tokens per second for each call, with the median marked. The table below has the same values.",
    title: (c) => clock(c.time), rows: (c) => [[speed(c).toFixed(1), "tokens per second", "--s3"], [String(c.output_tokens), "tokens written"], [middle.toFixed(1), "median shown here"]],
    draw: (root, x, y, slot, width) => {
      root.append(svg("line", { class: "ref", x1: PAD.left, x2: width - PAD.right, y1: y(middle), y2: y(middle) }));
      line(root, x, y, values, "--s3");
    },
  });
}
function drawSpread(calls) {
  const longest = Math.max(1, ...calls.map((c) => c.seconds)), size = [1, 2, 5, 10, 20, 50, 100].find((s) => longest / s <= 12) || 100;
  const bins = calls.length ? Array.from({ length: Math.floor(longest / size) + 1 }, (_, i) => ({ low: i * size, high: (i + 1) * size, n: 0 })) : [];
  calls.forEach((c) => { bins[Math.floor(c.seconds / size)].n++; });
  const most = Math.max(...bins.map((b) => b.n));
  chart($("spread-plot"), bins, {
    max: Math.max(1, most), whole: true, left: "0s", right: bins.length ? bins.at(-1).high + "s" : "", label: "Columns counting calls by response time.",
    title: (b) => `${b.low} to ${b.high} seconds`, rows: (b) => [[String(b.n), b.n === 1 ? "call" : "calls"]],
    draw: (root, x, y, slot) => bins.forEach((b, i) => {
      if (!b.n) return;
      root.append(column(x(i), Math.min(24, slot - 2), y(0), y(b.n), "--s3", true));
      if (b.n === most) root.append(svg("text", { class: "value", x: x(i), y: y(b.n) - 5, "text-anchor": "middle" }, String(b.n)));
    }),
  });
}
function drawLoad() {
  chart($("cpu-plot"), load, {
    max: 100, left: "Earlier", right: "Now", label: "Line of processor use since the page opened.", empty: "Collecting the first readings…",
    title: (s) => new Date(s.time).toLocaleTimeString(), rows: (s) => [[Math.round(s.cpu) + "%", "processor use", "--s3"], [s.busy ? "Yes" : "No", "model working"]],
    draw: (root, x, y) => line(root, x, y, load.map((s) => s.cpu), "--s3"),
  });
}
function drawSplit(ok) {
  const sums = PARTS.map(([k]) => ok.reduce((t, c) => t + (c[k] || 0), 0)), all = sums.reduce((a, b) => a + b, 0);
  if (!all) { $("insight").textContent = "No calls to analyse yet."; $("split").replaceChildren(); $("split-keys").replaceChildren(); return; }
  const share = sums.map((s) => s / all * 100), biggest = share.indexOf(Math.max(...share)), percent = Math.round(share[biggest]);
  $("insight").textContent = [
    `Loading the model takes ${percent}% of the time. Keeping it in memory would help most.`,
    `Reading prompts takes ${percent}% of the time. Shorter prompts would help most.`,
    `Writing answers takes ${percent}% of the time. Shorter answers would help most.`][biggest];
  const named = PARTS.map(([, name, color], i) => [`${name} ${share[i] > 0 && share[i] < 1 ? "under 1" : Math.round(share[i])}%`, color]);
  $("split").replaceChildren(...PARTS.map(([, , color], i) => { const seg = el("i"); seg.style.cssText = `background:var(${color});flex:${share[i]} 0 0`; seg.title = named[i][0]; return seg; }).filter((_, i) => share[i] > 0));
  $("split").setAttribute("aria-label", named.map(([n]) => n).join(", "));
  legend($("split-keys"), named);
}
function drawTable(calls) {
  const head = el("tr"), s = (v) => fixed(v, "s");
  ["Time", "Result", "Total", "Loading", "Reading", "Writing", "Prompt tokens", "Tokens written", "Tokens/s"].forEach((h) => head.append(el("th", "", h)));
  $("calls").replaceChildren(head, ...[...calls].reverse().slice(0, 100).map((c) => {
    const row = el("tr");
    [clock(c.time), c.ok ? "OK" : "Failed: " + c.error, s(c.seconds), s(c.load_seconds), s(c.prompt_seconds), s(c.output_seconds), c.prompt_tokens ?? "–", c.output_tokens ?? "–", fixed(speed(c))]
      .forEach((v) => row.append(el("td", "", String(v))));
    return row;
  }));
}
function drawReading() {
  const names = [...new Set(data.calls.map((c) => c.model))];
  const rows = names.map((name) => ({ name, rate: quantile(speeds(data.calls.filter((c) => c.ok && c.model === name)), .5) })).filter((r) => r.rate);
  rows.push({ name: "Average reader", rate: READER_TOKENS_PER_SECOND, reader: true });
  const most = Math.max(...rows.map((r) => r.rate));
  $("lanes").replaceChildren(...rows.flatMap((r) => {
    const bar = el("i", r.reader ? "reader" : "");
    bar.style.width = r.rate / most * 100 + "%";
    const track = el("div");
    track.append(bar);
    return [el("span", "", r.name), track, el("strong", "", r.rate.toFixed(1))];
  }));
}
function draw() {
  const names = [...new Set([data.current_model, ...data.calls.map((c) => c.model)])], picked = $("models").value;
  $("models").replaceChildren(...names.map((n) => new Option(n, n)));
  $("models").value = names.includes(picked) ? picked : data.current_model;
  const calls = data.calls.filter((c) => c.model === $("models").value), ok = calls.filter((c) => c.ok), times = ok.map((c) => c.seconds), failed = calls.length - ok.length;
  $("t-seconds").textContent = fixed(quantile(times, .5), "s");
  $("t-slow").textContent = fixed(quantile(times, .9), "s");
  $("t-speed").textContent = fixed(quantile(speeds(ok), .5));
  $("t-tokens").textContent = ok.reduce((t, c) => t + (c.output_tokens || 0), 0).toLocaleString("en-US");
  $("t-calls").textContent = calls.length.toLocaleString("en-US");
  $("t-failed").textContent = failed ? `Calls, ${failed} failed` : "Calls, none failed";
  drawSplit(ok); drawTimes(ok.slice(-SHOWN)); drawSpeed(ok.slice(-SHOWN)); drawSpread(ok); drawTable(calls); drawReading();
}
function drawLive() {
  const s = data.status, busy = data.busy_seconds, pc = data.computer, ram = pc.memory_used / pc.memory_total * 100;
  $("engine").classList.toggle("busy", busy !== null);
  $("engine-state").textContent = !s.reachable ? "Ollama is not reachable" : busy !== null ? `Working, ${Math.round(busy)}s so far` : s.loaded.length ? "Ready" : "Not loaded: the next call will take longer";
  $("engine-detail").textContent = !s.reachable ? "Start the Ollama app."
    : [`Ollama ${s.version}`, `${s.threads} processor threads`, ...s.loaded.map((m) => `${m.name} holds ${(m.bytes / 1e9).toFixed(1)} GB (${m.gpu_bytes ? "uses GPU" : "no GPU"})`)].join(" · ");
  $("cpu").textContent = Math.round(pc.cpu_percent) + "%";
  $("cpu-bar").style.width = pc.cpu_percent + "%";
  $("ram").textContent = `${(pc.memory_used / 2 ** 30).toFixed(1)} of ${(pc.memory_total / 2 ** 30).toFixed(0)} GB`;
  $("ram-bar").style.width = ram + "%";
  load.push({ time: Date.now(), cpu: pc.cpu_percent, busy: busy !== null });
  if (load.length > 60) load.shift();
  drawLoad();
}
async function refresh() {
  try {
    const response = await fetch("/api/performance?hours=" + $("hours").value);
    if (!response.ok) throw new Error();
    data = await response.json();
  } catch { $("engine-state").textContent = "Cannot reach the app server"; $("engine-detail").textContent = "Showing the last known data."; return; }
  // The page files update at once but the server only on restart, so the two can be out of step.
  const outdated = !data.computer;
  $("notice").hidden = !outdated;
  $("notice").textContent = "The app server is running an older version. Press Ctrl+C in its terminal and start it again to see live status.";
  if (!outdated) drawLive();
  // Redraw the rest only when the calls changed.
  const key = JSON.stringify([data.current_model, data.calls.length, data.calls.at(-1)?.id, data.calls[0]?.id]);
  if (key !== lastDrawn) { lastDrawn = key; draw(); }
}
legend($("keys"), PARTS.map(([, name, color]) => [name, color]));
$("hours").onchange = refresh;
$("models").onchange = draw;
addEventListener("resize", () => { if (data) { draw(); drawLoad(); } });
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, POLL_MS);
