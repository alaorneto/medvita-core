"use strict";

// Optional: every page of the patients app works without this file. The masks only format while typing;
// the server normalizes and validates what arrives, masked or not (#134).

const MASKS = {
  // 000.000.000-00
  cpf: (digits) => {
    if (digits.length > 11) return null;
    return digits.replace(/^(\d{3})(\d)/, "$1.$2").replace(/^(\d{3})\.(\d{3})(\d)/, "$1.$2.$3").replace(/\.(\d{3})(\d{1,2})$/, ".$1-$2");
  },
  // 000 0000 0000 0000 (#159)
  cns: (digits) => {
    if (digits.length > 15) return null;
    return digits
      .replace(/^(\d{3})(\d)/, "$1 $2")
      .replace(/^(\d{3}) (\d{4})(\d)/, "$1 $2 $3")
      .replace(/^(\d{3}) (\d{4}) (\d{4})(\d)/, "$1 $2 $3 $4");
  },
  // 00000-000
  cep: (digits) => {
    if (digits.length > 8) return null;
    return digits.replace(/^(\d{5})(\d)/, "$1-$2");
  },
  // (00) 0000-0000 or (00) 00000-0000
  phone: (digits) => {
    if (digits.length > 11) return null;
    if (digits.length <= 2) return digits.length ? `(${digits}` : "";
    const area = digits.slice(0, 2);
    const rest = digits.slice(2);
    const split = digits.length === 11 ? 5 : 4;
    return rest.length > split ? `(${area}) ${rest.slice(0, split)}-${rest.slice(split)}` : `(${area}) ${rest}`;
  },
};

for (const input of document.querySelectorAll("input[data-mask]")) {
  const mask = MASKS[input.dataset.mask];
  if (!mask) continue;
  const apply = (force) => {
    const value = input.value;
    // Something other than digits and the mask's own signs (a "+55", a letter) is left as typed.
    if (/[^\d.\-() ]/.test(value)) return;
    // Formatting mid-text would move the caret; that waits for the field to lose focus.
    if (!force && input.selectionStart !== value.length) return;
    const formatted = mask(value.replace(/\D/g, ""));
    if (formatted !== null && formatted !== value) input.value = formatted;
  };
  input.addEventListener("input", () => apply(false));
  input.addEventListener("blur", () => apply(true));
}

// Import in progress: the status region refreshes itself, as the "Atualizar" link does. When the batch leaves
// the running states, the whole page reloads so its next step (mapping, "Importar", report) appears.
const region = document.querySelector("[data-import-poll]");
if (region && region.id && window.fetch && window.DOMParser) {
  const started = Date.now();
  const every = 4000;
  const limit = 15 * 60 * 1000;
  const poll = async () => {
    if (Date.now() - started > limit) return;
    if (document.hidden) {
      setTimeout(poll, every);
      return;
    }
    try {
      const response = await fetch(window.location.href, { credentials: "same-origin", headers: { Accept: "text/html" } });
      if (!response.ok) return;
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const fresh = page.getElementById(region.id);
      if (!fresh) return;
      const now = [...region.children];
      const next = [...fresh.children];
      if (!fresh.hasAttribute("data-import-poll") || now.length !== next.length) {
        window.location.reload();
        return;
      }
      // The live line stays the same element (so a screen reader hears the change); the rest is swapped.
      now.forEach((element, index) => {
        const update = next[index];
        if (element.hasAttribute("data-import-live")) {
          if (element.innerHTML !== update.innerHTML) element.innerHTML = update.innerHTML;
        } else {
          element.replaceWith(document.importNode(update, true));
        }
      });
    } catch {
      return; // Offline or the session ended: the "Atualizar" link still works.
    }
    setTimeout(poll, every);
  };
  setTimeout(poll, every);
}

// Enhance the original POST in place. Server errors and duplicate checks keep the full form.
function patientSteps(steps) {
  const form = steps.closest("form");
  const sections = [...form.querySelectorAll(":scope > .form-section")];
  const review = form.querySelector("[data-patient-review]");
  const back = form.querySelector("[data-patient-back]");
  const next = form.querySelector("[data-patient-next]");
  const save = form.querySelector('[type="submit"]');
  if (sections.length !== 4 || !review || !next || !back || !save) return;
  const pages = [sections.slice(0, 1), sections.slice(1), [review]];
  let current = 0;

  function summary() {
    const fields = review.querySelector("[data-review-fields]");
    fields.replaceChildren();
    for (const section of sections) {
      const list = document.createElement("dl");
      for (const field of section.querySelectorAll(".form-grid > .form-field")) {
        const input = field.querySelector("input:checked, input:not([type=radio],[type=hidden],[type=checkbox]), select, textarea");
        if (!input || !input.value.trim()) continue;
        const label = field.querySelector("legend, .field-label, label");
        const term = document.createElement("dt");
        term.textContent = label?.firstChild?.textContent.trim() || input.name;
        const value = document.createElement("dd");
        if (input.type === "radio") value.textContent = input.labels[0].textContent;
        else if (input.tagName === "SELECT") value.textContent = input.selectedOptions[0].textContent;
        else value.textContent = input.value;
        list.append(term, value);
      }
      if (!list.childElementCount) continue;
      const heading = document.createElement("h3");
      heading.textContent = section.querySelector("legend").textContent;
      const edit = review.querySelector("template").content.firstElementChild.cloneNode(true);
      edit.setAttribute("aria-label", edit.textContent.trim() + " " + heading.textContent);
      edit.addEventListener("click", () => show(section === sections[0] ? 0 : 1, section));
      heading.append(edit);
      fields.append(heading, list);
    }
  }

  function show(index, focus = pages[index][0]) {
    current = index;
    pages.forEach((group, i) => {
      for (const panel of group) panel.hidden = i !== index;
      if (i === index) steps.children[i].setAttribute("aria-current", "step");
      else steps.children[i].removeAttribute("aria-current");
    });
    if (index === 2) summary();
    else review.querySelector("[data-review-fields]").replaceChildren();
    back.hidden = index === 0;
    next.hidden = index === 2;
    save.hidden = index !== 2;
    if (focus) {
      const heading = focus.querySelector("legend, h2");
      heading.tabIndex = -1;
      heading.focus();
    }
  }

  function advance() {
    for (const section of pages[current]) {
      for (const field of section.querySelectorAll("input, select, textarea")) {
        if (!field.reportValidity()) return;
      }
    }
    show(current + 1);
  }
  back.addEventListener("click", () => show(current - 1));
  next.addEventListener("click", advance);
  form.addEventListener("invalid", (event) => {
    const index = pages.findIndex((group) => group.some((section) => section.contains(event.target)));
    if (index >= 0 && index !== current) show(index, null);
  }, true);
  // Intercept Enter before the core marks the POST as submitted.
  form.addEventListener("submit", (event) => {
    if (current < 2) {
      event.preventDefault();
      advance();
    }
  }, true);
  steps.hidden = false;
  show(0, null);
}

for (const steps of document.querySelectorAll("[data-patient-steps]")) patientSteps(steps);
