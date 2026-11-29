// Optional script of the records pages (#157): every page works without it.
//
// - A form marked data-unsaved-warning (the encounter and document editors) asks before the page is
//   left with something typed and not saved; submitting the form never asks.
// - In a bar marked data-enter-action (the ICD-10 search, the item used, the template's name), Enter
//   presses the bar's own button instead of the form's default one, which saves the draft. The hint
//   that says so without the script (data-script-hides) is hidden.
(function () {
  "use strict";

  function warnBeforeLeaving(form) {
    var changed = false;
    form.addEventListener("input", function () {
      changed = true;
    });
    form.addEventListener("change", function () {
      changed = true;
    });
    form.addEventListener("submit", function () {
      changed = false;
    });
    window.addEventListener("beforeunload", function (event) {
      if (!changed) {
        return;
      }
      event.preventDefault();
      event.returnValue = "";
    });
  }

  function enterPressesTheBarButton(bar) {
    var button = bar.querySelector('button[type="submit"]');
    if (!button) {
      return;
    }
    bar.addEventListener("keydown", function (event) {
      var target = event.target;
      if (event.key !== "Enter" || !target || target.tagName !== "INPUT" || target.type === "checkbox") {
        return;
      }
      event.preventDefault();
      button.click();
    });
  }

  document.querySelectorAll("form[data-unsaved-warning]").forEach(warnBeforeLeaving);
  document.querySelectorAll("[data-enter-action]").forEach(enterPressesTheBarButton);
  document.querySelectorAll("[data-script-hides]").forEach(function (hint) {
    hint.hidden = true;
    document.querySelectorAll('[aria-describedby="' + hint.id + '"]').forEach(function (field) {
      field.removeAttribute("aria-describedby");
    });
  });
})();
