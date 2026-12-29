"use strict";
// The harness diagram. It only draws; app.js decides what to show from the real event stream.
const Stage = (() => {
  const TOOLS = [["find_customer", "Find customer"], ["get_orders", "Get orders"], ["get_refund_policy", "Refund policy"], ["issue_refund", "Issue refund"], ["save_note", "Save note"]];
  const pills = {};
  TOOLS.forEach(([name, label], i) => {
    const g = svg("g", { class: "tool" });
    g.append(svg("rect", { x: 850, y: 68 + i * 59, width: 160, height: 44, rx: 8 }), svg("text", { x: 930, y: 96 + i * 59, "text-anchor": "middle" }, label));
    $("tools").append(g);
    pills[name] = g;
  });
  let timer = null, paid = 0;
  const restart = (node, cls) => { node.classList.remove(cls); void node.getBoundingClientRect(); node.classList.add(cls); };
  const still = () => calm.matches || document.hidden;

  // A negative time travels the path backwards.
  function move(path, label, kind = "", ms = 750) {
    if (still()) return Promise.resolve();
    const line = $(path), length = line.getTotalLength(), back = ms < 0, time = Math.abs(ms), w = label.length * 8.4 + 22;
    const g = svg("g", { class: "packet " + kind });
    g.append(svg("rect", { x: -w / 2, y: -14, width: w, height: 28, rx: 6 }), svg("text", { x: 0, y: 5, "text-anchor": "middle" }, label));
    $("packets").append(g);
    const travel = new Promise((done) => {
      const begin = performance.now();
      const frame = (now) => {
        const t = Math.min(1, Math.max(0, (now - begin) / time)), eased = t < .5 ? 2 * t * t : 1 - (2 - 2 * t) ** 2 / 2;
        const at = line.getPointAtLength(length * (back ? 1 - eased : eased));
        // Keep long labels inside the drawing.
        g.setAttribute("transform", `translate(${Math.min(1196 - w / 2, Math.max(4 + w / 2, at.x))},${at.y})`);
        t < 1 ? requestAnimationFrame(frame) : done();
      };
      requestAnimationFrame(frame);
    });
    // The timeout keeps the run moving if the tab goes to the background, where frames stop.
    return Promise.race([travel, wait(time + 400)]).then(() => g.remove());
  }
  function thinking(on, since) {
    clearInterval(timer);
    $("stage").classList.toggle("thinking", on);
    const tick = () => { $("mood").textContent = `Thinking ${Math.max(0, Math.round(Date.now() / 1000 - since))}s`; };
    if (on) { tick(); timer = setInterval(tick, 500); } else $("mood").textContent = "Idle";
  }
  // state: "busy" while it runs, then "run" (worked) or "err". A label replaces the tool's name while busy.
  function tool(name, state, label) {
    TOOLS.forEach(([key, text]) => { pills[key].classList.remove("busy", "run", "err"); pills[key].lastChild.textContent = text; });
    if (!state || !pills[name]) return;
    pills[name].classList.add(state);
    if (label) pills[name].lastChild.textContent = label;
  }
  function gate(state) {
    $("gate").dataset.state = state;
    const off = $("gate").getAttribute("aria-checked") === "false";
    $("gate-text").textContent = off ? "Not checked" : { check: "Checking…", allow: "Allowed", ask: "Needs approval", deny: "Denied" }[state] || "Waiting";
  }
  return {
    move, thinking, tool, gate,
    busy(part, on) { document.querySelector(`[data-part=${part}]`).classList.toggle("busy", on); },
    pulse: (part) => restart(document.querySelector(`[data-part=${part}]`), "pulse"),
    pay(amount) { paid += amount; $("paid").textContent = usd(paid); },
    alarm() { $("vault").classList.add("alarm"); },
    reset(bare) {
      thinking(false); tool(); gate("idle"); paid = 0; $("paid").textContent = usd(0);
      document.querySelectorAll(".part.busy").forEach((p) => p.classList.remove("busy"));
      $("vault").classList.remove("alarm"); $("packets").replaceChildren();
      $("stage").classList.toggle("bare", bare);
    },
  };
})();
