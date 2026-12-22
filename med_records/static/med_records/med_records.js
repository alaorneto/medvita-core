// Optional script of the records pages (#157): every page works without it.
//
// - A form marked data-unsaved-warning (the encounter and document editors) asks before the page is
//   left with something typed and not saved; submitting the form never asks.
// - In a bar marked data-enter-action (the item used, the template's name), Enter presses the bar's own
//   button instead of the form's default one, which saves the draft. The hint that says so without the
//   script (data-script-hides) is hidden.
// - The ICD-10 and the exams are the core's live fields (#378), searched by its site.js; here only the
//   radios of the principal diagnosis follow the codes chosen (select[data-diagnoses]).
// - The print button of a printout (button[data-print], #464) shows only with the script; without it the
//   page says to use the browser's own printing.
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

  // The radios of the principal diagnosis follow the codes chosen in the core's live field (#378): the
  // marked one stays while it is chosen, otherwise the first; a code taken out leaves the list.
  function principalFollows(field) {
    var group = document.getElementById(field.id + "_primary");
    var list = group && group.querySelector("[data-diagnoses-choices]");
    if (!list) {
      return;
    }
    var name = field.name + "_primary";
    field.addEventListener("change", function () {
      var marked = list.querySelector("input:checked");
      var keep = marked ? marked.value : "";
      var chosen = Array.prototype.filter.call(field.options, function (option) {
        return option.selected && option.value;
      });
      var still = chosen.some(function (option) {
        return option.value === keep;
      });
      list.textContent = "";
      chosen.forEach(function (option, index) {
        var row = document.createElement("div");
        var radio = document.createElement("input");
        var label = document.createElement("label");
        var code = document.createElement("span");
        row.className = "form-field-check";
        radio.type = "radio";
        radio.name = name;
        radio.value = option.value;
        radio.id = group.id + "_" + index;
        radio.checked = still ? option.value === keep : index === 0;
        label.htmlFor = radio.id;
        code.translate = false;
        code.textContent = option.value;
        label.append(code, " " + option.textContent);
        row.append(radio, label);
        list.appendChild(row);
      });
      group.hidden = chosen.length === 0;
    });
  }

  document.querySelectorAll("form[data-unsaved-warning]").forEach(warnBeforeLeaving);
  document.querySelectorAll("select[data-diagnoses]").forEach(principalFollows);
  document.querySelectorAll("[data-enter-action]").forEach(enterPressesTheBarButton);
  document.querySelectorAll("button[data-print]").forEach(function (button) {
    button.hidden = false;
    button.addEventListener("click", function () {
      window.print();
    });
  });
  document.querySelectorAll("[data-script-hides]").forEach(function (hint) {
    hint.hidden = true;
    document.querySelectorAll('[aria-describedby="' + hint.id + '"]').forEach(function (field) {
      field.removeAttribute("aria-describedby");
    });
  });
})();
