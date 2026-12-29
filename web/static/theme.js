"use strict";
// Loaded in <head>, before the page is drawn, so the wrong theme never flashes.
(() => {
  const root = document.documentElement, system = matchMedia("(prefers-color-scheme: dark)");
  const saved = () => { try { return localStorage.getItem("theme"); } catch { return null; } };
  let chosen = null; // used when storage is blocked
  const apply = () => {
    root.dataset.theme = saved() || chosen || (system.matches ? "dark" : "light");
    const button = document.getElementById("theme");
    if (button) button.textContent = root.dataset.theme === "dark" ? "Light theme" : "Dark theme";
  };
  apply();
  system.addEventListener("change", apply);
  addEventListener("storage", apply); // keeps other open tabs in step
  addEventListener("DOMContentLoaded", () => {
    apply();
    document.getElementById("theme").addEventListener("click", () => {
      chosen = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem("theme", chosen); } catch { /* lasts until the page is reloaded */ }
      apply();
    });
  });
})();
