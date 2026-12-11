(function () {
  var PRESET_KEY = "theme-preset";
  var LEGACY_KEY = "theme";
  var root = document.documentElement;
  var PRESETS = {
    "strict-tokyo": { theme: "dark", color: "#1a1b26" },
    "strict-sunny": { theme: "light", color: "#fff6df" },
    "fluent-storm": { theme: "dark", color: "#161a22" },
    "fluent-aero": { theme: "light", color: "#dfe9f5" },
    "shadcn-lumin": { theme: "light", color: "#ffffff" }
  };
  function systemPreset() {
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "strict-tokyo" : "strict-sunny";
  }
  function initialPreset() {
    try {
      var saved = localStorage.getItem(PRESET_KEY);
      if (saved === "fluent-glass") return "fluent-aero";
      if (PRESETS[saved]) return saved;
      var legacy = localStorage.getItem(LEGACY_KEY);
      if (legacy === "dark") return "strict-tokyo";
      if (legacy === "light") return "strict-sunny";
    } catch (e) {}
    return systemPreset();
  }
  var preset = initialPreset();
  function applyPreset(next, save) {
    if (!PRESETS[next]) next = "strict-sunny";
    preset = next;
    root.setAttribute("data-theme-preset", next);
    root.setAttribute("data-theme", PRESETS[next].theme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", PRESETS[next].color);
    if (save) {
      try {
        localStorage.setItem(PRESET_KEY, next);
        localStorage.setItem(LEGACY_KEY, PRESETS[next].theme);
      } catch (e) {}
    }
    document.querySelectorAll(".theme-option").forEach(function (option) {
      var active = option.getAttribute("data-theme-preset-option") === next;
      option.setAttribute("aria-checked", active ? "true" : "false");
      option.classList.toggle("is-active", active);
    });
  }
  applyPreset(preset, false);
  function mount() {
    var button = document.getElementById("themeSettingsButton");
    var panel = document.getElementById("themeSettingsPanel");
    if (!button || !panel) return;
    function close() {
      panel.hidden = true;
      button.setAttribute("aria-expanded", "false");
    }
    function toggle() {
      var open = panel.hidden;
      panel.hidden = !open;
      button.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) {
        var current = panel.querySelector('[aria-checked="true"]');
        if (current) current.focus({ preventScroll: true });
      }
    }
    button.addEventListener("click", toggle);
    panel.querySelectorAll(".theme-option").forEach(function (option) {
      option.addEventListener("click", function () {
        applyPreset(option.getAttribute("data-theme-preset-option"), true);
        close();
        button.focus();
      });
    });
    document.addEventListener("click", function (event) {
      var holder = panel.parentNode;
      if (!panel.hidden && holder && !holder.contains(event.target)) close();
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && !panel.hidden) {
        close();
        button.focus();
      }
    });
    applyPreset(preset, false);
  }
  if (document.body) mount();
  else document.addEventListener("DOMContentLoaded", mount);
})();
