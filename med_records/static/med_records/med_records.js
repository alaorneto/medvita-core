// Optional script of the records pages (#157): every page works without it.
//
// - A form marked data-unsaved-warning (the encounter and document editors) asks before the page is
//   left with something typed and not saved; submitting the form never asks.
// - In a bar marked data-enter-action (the ICD-10 search, the item used, the template's name), Enter
//   presses the bar's own button instead of the form's default one, which saves the draft. The hint
//   that says so without the script (data-script-hides) is hidden.
// - A picker (data-diagnoses, #352: the diagnoses of a section, the exams of the lab order) searches as one types:
//   a pause of 300 ms sends the term by POST to its search route (never in the URL) and the options come as boxes
//   under it. Ticking a box adds its row at once and clearing it takes the row out; nothing is saved until a
//   button of the editor is pressed. Without the script "Acrescentar os marcados" adds the boxes, saving first.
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

  function diagnosesField(box) {
    var name = box.getAttribute("data-diagnoses");
    var list = box.querySelector("[data-diagnoses-list]");
    var empty = box.querySelector("[data-diagnoses-empty]");
    var template = box.querySelector("template[data-diagnosis-row]");
    var picker = box.querySelector("[data-picker]");
    var input = picker && picker.querySelector("[data-picker-input]");
    var results = picker && picker.querySelector("[data-picker-results]");
    var url = picker && picker.getAttribute("data-picker-url");
    var form = box.closest("form");
    if (!list || !template || !input || !results || !url || !form || !window.fetch) {
      return;
    }
    var timer = null;
    var asked = 0;

    function rows() {
      return Array.prototype.slice.call(list.querySelectorAll("[data-diagnosis]"));
    }

    function settle() {
      var all = rows();
      if (empty) {
        empty.hidden = all.length > 0;
      }
      var radio = all.length && all[0].querySelector('input[type="radio"]');
      if (radio && !list.querySelector('input[type="radio"]:checked')) {
        radio.checked = true;
      }
    }

    function fill(node, code, description) {
      // The row's template carries __code__ and __description__: replaced in attributes and text, never as markup.
      var swap = function (text) {
        return text.split("__code__").join(code).split("__description__").join(description);
      };
      if (node.nodeType === 3) {
        node.nodeValue = swap(node.nodeValue);
        return;
      }
      Array.prototype.forEach.call(node.attributes || [], function (attribute) {
        attribute.value = swap(attribute.value).trim();
      });
      Array.prototype.forEach.call(node.childNodes, function (child) {
        fill(child, code, description);
      });
    }

    function addRow(code, description) {
      if (list.querySelector('[data-diagnosis="' + CSS.escape(code) + '"]')) {
        return;
      }
      var row = template.content.firstElementChild.cloneNode(true);
      fill(row, code, description);
      list.appendChild(row);
      settle();
    }

    function removeRow(code, refocus) {
      var row = list.querySelector('[data-diagnosis="' + CSS.escape(code) + '"]');
      if (row) {
        row.remove();
      }
      var option = results.querySelector('[data-picker-option][data-code="' + CSS.escape(code) + '"]');
      if (option) {
        option.checked = false;
      }
      settle();
      if (refocus) {
        input.focus();
      }
    }

    function search() {
      var term = input.value.trim();
      var ticket = ++asked;
      if (term.length < 2) {
        results.replaceChildren();
        return;
      }
      var data = new FormData();
      data.append("csrfmiddlewaretoken", form.querySelector('input[name="csrfmiddlewaretoken"]').value);
      data.append("field", name);
      data.append("q", term);
      rows().forEach(function (row) {
        data.append("chosen", row.getAttribute("data-diagnosis"));
      });
      box.querySelectorAll("[data-picker-present]").forEach(function (item) {
        data.append("chosen", item.getAttribute("data-picker-present"));
      });
      results.setAttribute("aria-busy", "true");
      fetch(url, { method: "POST", body: data, credentials: "same-origin" })
        .then(function (response) {
          return response.ok ? response.text() : "";
        })
        .then(function (html) {
          if (ticket !== asked) {
            return;
          }
          var page = new DOMParser().parseFromString(html, "text/html");
          results.replaceChildren.apply(results, Array.prototype.slice.call(page.body.childNodes));
        })
        .catch(function () {})
        .then(function () {
          results.removeAttribute("aria-busy");
        });
    }

    picker.querySelectorAll("[data-script-hides]").forEach(function (part) {
      part.hidden = true;
    });
    input.addEventListener("input", function () {
      window.clearTimeout(timer);
      timer = window.setTimeout(search, 300);
    });
    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        event.stopPropagation();
        window.clearTimeout(timer);
        search();
      } else if (event.key === "Escape" && input.value) {
        event.preventDefault();
        input.value = "";
        results.replaceChildren();
      } else if (event.key === "ArrowDown") {
        var first = results.querySelector("[data-picker-option]");
        if (first) {
          event.preventDefault();
          first.focus();
        }
      }
    });
    results.addEventListener("keydown", function (event) {
      var options = Array.prototype.slice.call(results.querySelectorAll("[data-picker-option]"));
      var at = options.indexOf(event.target);
      if (at < 0) {
        return;
      }
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        var next = at + (event.key === "ArrowDown" ? 1 : -1);
        (next < 0 ? input : options[Math.min(next, options.length - 1)]).focus();
      } else if (event.key === "Escape") {
        event.preventDefault();
        input.focus();
      } else if (event.key === "Enter") {
        event.preventDefault();
        event.stopPropagation();
        event.target.click();
      }
    });
    results.addEventListener("change", function (event) {
      var option = event.target;
      if (!option.matches || !option.matches("[data-picker-option]")) {
        return;
      }
      var code = option.getAttribute("data-code");
      if (option.checked) {
        addRow(code, option.getAttribute("data-description") || "");
      } else {
        removeRow(code);
      }
    });
    list.addEventListener("click", function (event) {
      var button = event.target.closest && event.target.closest("[data-diagnosis-remove]");
      if (!button) {
        return;
      }
      event.preventDefault();
      removeRow(button.closest("[data-diagnosis]").getAttribute("data-diagnosis"), true);
    });
  }

  document.querySelectorAll("form[data-unsaved-warning]").forEach(warnBeforeLeaving);
  document.querySelectorAll("[data-diagnoses]").forEach(diagnosesField);
  document.querySelectorAll("[data-enter-action]").forEach(enterPressesTheBarButton);
  document.querySelectorAll("[data-script-hides]").forEach(function (hint) {
    hint.hidden = true;
    document.querySelectorAll('[aria-describedby="' + hint.id + '"]').forEach(function (field) {
      field.removeAttribute("aria-describedby");
    });
  });
})();
