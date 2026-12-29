"use strict";
// The live step list. One step runs at a time; it shows a timer, then its outcome.
const Steps = (() => {
  let current = null, timer = null;
  function start(label, source = "harness", since = Date.now() / 1000) {
    if (current) finish(current.label);
    const node = el("li", "running " + source), name = el("span", "", label + "…"), time = el("time");
    node.append(el("i"), name, time);
    $("steps").querySelector(".hint")?.remove();
    $("steps").append(node);
    current = { node, name, time, label };
    const tick = () => { const s = Math.round(Date.now() / 1000 - since); time.textContent = s > 0 ? s + "s" : ""; };
    tick();
    timer = setInterval(tick, 500);
  }
  // state: "done", "bad" for a refusal or failure, "warn" for something a person should notice
  function finish(label, state = "done", seconds) {
    if (!current) return;
    clearInterval(timer);
    current.node.classList.replace("running", state);
    current.name.textContent = label;
    current.time.textContent = seconds >= 1 ? Math.round(seconds) + "s" : "";
    current = null;
  }
  return { start, finish, active: () => Boolean(current), reset() { clearInterval(timer); current = null; $("steps").replaceChildren(); } };
})();
