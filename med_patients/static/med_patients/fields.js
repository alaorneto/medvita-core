// Optional (#350): every page works without this file, and the server checks what arrives, masked or not.
// For each input of a UnitInput (med_patients/fields.py, `data-unit-mask`):
// - the mask lets in only what fits: digits, one comma, the decimals of the field, the digits of its maximum;
// - leaving the field checks the range and shows the server's own message under it, with the help hidden;
//   once shown, the message is checked again at each change and leaves as soon as the value fits.
// Nothing typed is ever discarded by an error: the value stays as it is.

const DONE = "unitMaskReady";

function digitsOf(text) {
  return text.replace(/\D/g, "");
}

function integerDigits(input) {
  const max = input.dataset.max;
  if (!max) return 9;
  return String(Math.trunc(Math.abs(Number(max)))).length;
}

function groupThousands(digits) {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

const MASKS = {
  integer(value, input) {
    return digitsOf(value).slice(0, integerDigits(input));
  },
  // "365" in a field of 2 integer digits and 1 decimal becomes "36,5"; a dot is a comma ("2.105" is "2,10").
  decimal(value, input) {
    const places = Number(input.dataset.decimals || 2);
    const room = integerDigits(input);
    const text = value.replace(/\./g, ",").replace(/[^\d,]/g, "");
    const comma = text.indexOf(",");
    let whole = comma === -1 ? text : text.slice(0, comma);
    let fraction = comma === -1 ? "" : digitsOf(text.slice(comma + 1));
    if (comma === -1 && whole.length > room) {
      fraction = whole.slice(room);
      whole = whole.slice(0, room);
      return `${whole},${fraction.slice(0, places)}`;
    }
    whole = whole.slice(0, room);
    return comma === -1 ? whole : `${whole},${fraction.slice(0, places)}`;
  },
  // Reais as the server reads them: thousands grouped while typing, a comma and two places ("1.500,00").
  money(value) {
    const text = value.replace(/[^\d,]/g, "");
    const comma = text.indexOf(",");
    const whole = digitsOf(comma === -1 ? text : text.slice(0, comma)).replace(/^0+(?=\d)/, "").slice(0, 12);
    if (comma === -1) return groupThousands(whole);
    return `${groupThousands(whole || "0")},${digitsOf(text.slice(comma + 1)).slice(0, 2)}`;
  },
  // "12080" becomes "120/80": the systolic takes three digits when it starts with 1 or 2, else two.
  pressure(value) {
    const parts = value.split(/[/xX×\s]+/);
    if (parts.length > 1) {
      const first = digitsOf(parts[0]).slice(0, 3);
      const second = digitsOf(parts.slice(1).join("")).slice(0, 3);
      return `${first}/${second}`;
    }
    const digits = digitsOf(value).slice(0, 6);
    const head = /^[12]/.test(digits) ? 3 : 2;
    return digits.length > head ? `${digits.slice(0, head)}/${digits.slice(head)}` : digits;
  },
};

function numberOf(input) {
  const value = input.value.trim();
  if (!value) return null;
  if (input.dataset.unitMask === "money") return Number(value.replace(/\./g, "").replace(",", "."));
  return Number(value.replace(",", "."));
}

function outOfRange(input) {
  if (input.dataset.unitMask === "pressure") return false; // The server tells each of the two numbers.
  const number = numberOf(input);
  if (number === null || Number.isNaN(number)) return false;
  const { min, max } = input.dataset;
  return (min !== undefined && number < Number(min)) || (max !== undefined && number > Number(max));
}

function field(input) {
  return input.closest(".form-field");
}

function showError(input, message) {
  const box = field(input);
  if (!box) return;
  const id = `${input.id}_error`;
  let list = document.getElementById(id);
  if (!list) {
    list = document.createElement("ul");
    list.className = "errorlist";
    list.id = id;
    list.dataset.unitMaskError = "";
    list.append(document.createElement("li"));
    box.append(list);
  }
  list.firstElementChild.textContent = message;
  const help = box.querySelector(":scope > .helptext");
  if (help) help.hidden = true;
  input.setAttribute("aria-invalid", "true");
  const described = (input.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean);
  if (!described.includes(id)) input.setAttribute("aria-describedby", [...described, id].join(" "));
}

function clearError(input) {
  const list = document.getElementById(`${input.id}_error`);
  // Only the message this script wrote leaves: the server's stays until the page is sent again.
  if (!list || !("unitMaskError" in list.dataset)) return;
  list.remove();
  const box = field(input);
  const help = box && box.querySelector(":scope > .helptext");
  if (help) help.hidden = false;
  input.removeAttribute("aria-invalid");
  const described = (input.getAttribute("aria-describedby") || "").split(/\s+/).filter((name) => name && name !== list.id);
  if (described.length) input.setAttribute("aria-describedby", described.join(" "));
  else input.removeAttribute("aria-describedby");
}

function check(input) {
  const message = input.dataset.rangeMessage;
  if (message && outOfRange(input)) showError(input, message);
  else clearError(input);
}

function wire(input) {
  if (input.dataset[DONE]) return;
  input.dataset[DONE] = "1";
  const mask = MASKS[input.dataset.unitMask];
  if (!mask) return;
  input.addEventListener("input", () => {
    const masked = mask(input.value, input);
    if (masked !== input.value) {
      const fromEnd = input.value.length - (input.selectionEnd ?? input.value.length);
      input.value = masked;
      const caret = Math.max(0, masked.length - fromEnd);
      input.setSelectionRange(caret, caret);
    }
    if (input.getAttribute("aria-invalid") === "true") check(input);
  });
  input.addEventListener("blur", () => check(input));
}

function wireAll(root) {
  for (const input of root.querySelectorAll("input[data-unit-mask]")) wire(input);
}

wireAll(document);
// Fragments swapped in later (a live search, a card added to the editor) bring their own fields.
new MutationObserver((changes) => {
  for (const change of changes) {
    for (const node of change.addedNodes) {
      if (node instanceof Element) wireAll(node);
    }
  }
}).observe(document.body, { childList: true, subtree: true });
