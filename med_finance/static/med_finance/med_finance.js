"use strict";

// Optional: every page of the finance app works without this file; it only saves a look and a click.

// Payment (#132): installments and the authorization code belong to the cards. A field marked with
// data-payment-only="<methods>" folds away (and is not sent) for the other methods; without this
// script every field shows and the server validates them.
for (const select of document.querySelectorAll("select[data-payment-method]")) {
  const form = select.form;
  const only = form ? [...form.querySelectorAll("[data-payment-only]")] : [];
  if (!only.length) continue;
  const fold = () => {
    for (const input of only) {
      const shown = input.dataset.paymentOnly.split(" ").includes(select.value);
      const wrapper = input.closest(".form-field") || input;
      wrapper.hidden = !shown;
      input.disabled = !shown;
    }
  };
  select.addEventListener("change", fold);
  fold();
}

// The change (#465): what was handed over minus the amount, said beside the field as it is typed. Only
// a look: the server calculates the change it records.
const cents = (text) => {
  const clean = text.replace(/[R$\s.]/g, "");
  return /^\d+(,\d{1,2})?$/.test(clean) ? Math.round(Number(clean.replace(",", ".")) * 100) : null;
};
for (const tendered of document.querySelectorAll("input[data-change-label]")) {
  const amount = tendered.form && tendered.form.elements.namedItem("amount");
  if (!amount) continue;
  const said = document.createElement("p");
  said.className = "payment-change";
  said.setAttribute("role", "status");
  (tendered.closest(".form-field") || tendered.parentElement).append(said);
  const tell = () => {
    const [due, given] = [cents(amount.value), cents(tendered.value)];
    const change = due === null || given === null ? -1 : given - due;
    const value = (change / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
    said.textContent = change >= 0 ? `${tendered.dataset.changeLabel}: ${value}` : "";
  };
  for (const input of [amount, tendered]) input.addEventListener("input", tell);
  tell();
}

// Printing: a button that opens the browser's print dialog, shown only when this script runs.
for (const button of document.querySelectorAll("button[data-print]")) {
  button.hidden = false;
  button.addEventListener("click", () => window.print());
}

// Masks (#159): they only format while typing; the server normalizes and validates what arrives,
// masked or not. A value with other signs (a "+55", a letter) is left as typed.
const MASKS = {
  // 000.000.000-00 while it fits a CPF, then 00.000.000/0000-00
  "tax-id": (digits) => {
    if (digits.length > 14) return null;
    if (digits.length <= 11) {
      return digits
        .replace(/^(\d{3})(\d)/, "$1.$2")
        .replace(/^(\d{3})\.(\d{3})(\d)/, "$1.$2.$3")
        .replace(/\.(\d{3})(\d{1,2})$/, ".$1-$2");
    }
    return digits
      .replace(/^(\d{2})(\d)/, "$1.$2")
      .replace(/^(\d{2})\.(\d{3})(\d)/, "$1.$2.$3")
      .replace(/\.(\d{3})(\d)/, ".$1/$2")
      .replace(/(\d{4})(\d{1,2})$/, "$1-$2");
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
    if (/[^\d.\-/() ]/.test(value)) return;
    // Formatting mid-text would move the caret; that waits for the field to lose focus.
    if (!force && input.selectionStart !== value.length) return;
    const formatted = mask(value.replace(/\D/g, ""));
    if (formatted !== null && formatted !== value) input.value = formatted;
  };
  input.addEventListener("input", () => apply(false));
  input.addEventListener("blur", () => apply(true));
}

const inReais = (value) => (value / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });

// Contas a pagar (#466): how many bills are marked and how much they add up to, before paying them
// together. The marks belong to the form by their `form` attribute, so it works without this script.
for (const form of document.querySelectorAll("form[data-marked-form]")) {
  const text = form.querySelector("[data-marked-text]");
  const submit = form.querySelector("[data-marked-submit]");
  const clear = form.querySelector("[data-marked-clear]");
  const hint = text.textContent;
  const marks = () => [...document.querySelectorAll(`input[type="checkbox"][form="${form.id}"]`)];
  const tell = () => {
    const marked = marks().filter((box) => box.checked);
    const total = marked.reduce((sum, box) => sum + Number(box.dataset.amount), 0);
    const words = marked.length === 1 ? text.dataset.one : text.dataset.many;
    text.textContent = marked.length ? `${marked.length} ${words} · ${inReais(total)}` : hint;
    submit.querySelector("span").textContent =
      marked.length === 1 ? submit.dataset.one : submit.dataset.many.replace("%n", String(marked.length));
    submit.hidden = clear.hidden = !marked.length;
    form.classList.toggle("has-marks", marked.length > 0);
  };
  document.addEventListener("change", (event) => {
    if (event.target.matches(`input[form="${form.id}"]`)) tell();
  });
  clear.addEventListener("click", () => {
    for (const box of marks()) box.checked = false;
    tell();
  });
  // The live search swaps the table, and its marks with it. Only the page's own children are watched:
  // the text this bar writes is deeper, so it never wakes the watcher.
  const table = document.getElementById("bill-table");
  if (table) new MutationObserver(tell).observe(table.parentElement, { childList: true });
  window.addEventListener("pageshow", tell);
  tell();
}

// Registrar pagamentos (#466): what leaves the account as the values change; the server adds it again.
for (const form of document.querySelectorAll("form[data-pay-many]")) {
  const said = form.querySelector("[data-pay-total]");
  const inputs = [...form.querySelectorAll('input[name$="-amount"], input[name$="-interest_amount"]')];
  const tell = () => {
    const values = inputs.map((input) => (input.value.trim() ? cents(input.value) : 0));
    said.textContent = values.includes(null)
      ? ""
      : `${said.dataset.label}: ${inReais(values.reduce((sum, value) => sum + value, 0))}`;
  };
  for (const input of inputs) input.addEventListener("input", tell);
  tell();
}

// Nova conta a pagar (#466): the installments or the next dates follow what is typed. The server
// calculates them and posts nothing; without this script the button "Ver as contas antes" does the same.
for (const form of document.querySelectorAll("form[data-bill-form]")) {
  const plan = document.getElementById("bill-plan");
  const post = form.querySelector("[data-post-button] span");
  form.querySelector("[data-plan-button]").hidden = true;
  const mode = () => (form.querySelector('input[name="mode"]:checked') || {}).value;
  const rename = () => {
    for (const template of form.querySelectorAll("template[data-label-for]")) {
      const input = form.elements.namedItem(template.dataset.labelFor);
      const label = input && form.querySelector(`label[for="${input.id}"]`);
      if (label && template.dataset.mode === mode()) label.firstChild.textContent = template.innerHTML;
    }
  };
  const say = () => {
    const shown = plan.querySelector("[data-post-label]");
    if (shown) post.textContent = shown.dataset.postLabel;
  };
  let waiting = 0;
  let asked = 0;
  const ask = async () => {
    const turn = ++asked;
    const body = new FormData(form);
    body.set("preview", "region");
    try {
      const answer = await fetch(window.location.pathname, { method: "POST", body, credentials: "same-origin" });
      const html = answer.ok ? await answer.text() : null;
      // An answer that a newer question overtook, or a page that is not the plan (a sign-in), is dropped.
      if (html === null || turn !== asked || !html.includes("data-post-label")) return;
      plan.innerHTML = html;
      say();
    } catch {
      // Offline: what is on the page stays, and posting still says what is wrong.
    }
  };
  const later = () => {
    clearTimeout(waiting);
    waiting = setTimeout(ask, 350);
  };
  const follows = ["mode", "amount", "installments", "due_date", "day_of_month", "interval_months", "end_date"];
  const changed = (event) => {
    if (!follows.includes(event.target.name)) return;
    if (event.target.name === "mode") rename();
    later();
  };
  form.addEventListener("input", changed);
  form.addEventListener("change", changed);
  rename();
  say();
}
