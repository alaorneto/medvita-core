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
