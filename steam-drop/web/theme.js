(function () {
  var KEY = "theme";
  var root = document.documentElement;
  var saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) {}
  if (saved === "dark" || saved === "light") root.setAttribute("data-theme", saved);
  function isDark() {
    if (saved === "dark") return true;
    if (saved === "light") return false;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  }
  var button = document.createElement("button");
  button.type = "button";
  button.className = "theme-toggle";
  button.setAttribute("aria-label", "Переключить тему");
  function render() { button.textContent = isDark() ? "\u2600" : "\u263E"; }
  render();
  button.addEventListener("click", function () {
    saved = isDark() ? "light" : "dark";
    root.setAttribute("data-theme", saved);
    try { localStorage.setItem(KEY, saved); } catch (e) {}
    render();
  });
  function mount() { document.body.appendChild(button); render(); }
  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount);
})();
