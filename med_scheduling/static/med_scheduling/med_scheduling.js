"use strict";

// Optional: every page of the scheduling app works without this file; it only saves a click.

// Booking: a duration nobody typed follows the kind picked, as the "Atualizar horários" button
// does on the server. The select carries the duration of each kind it offers.
const bindKindDurations = select => {
  const form = select.form;
  const typed = form && form.querySelector('[data-duration="typed"]');
  const suggested = form && form.querySelector('[data-duration="suggested"]');
  if (!typed || !suggested) return;
  let durations;
  try {
    durations = JSON.parse(select.dataset.kindDurations);
  } catch {
    return;
  }
  select.addEventListener("change", () => {
    const minutes = durations[select.value];
    if (minutes === undefined) return;
    if (typed.value === "" || typed.value === suggested.value) typed.value = String(minutes);
    suggested.value = String(minutes);
  });
};
for (const select of document.querySelectorAll("[data-kind-durations]")) bindKindDurations(select);

// Booking (#204): picking another schedule brings its kinds at once, as "Trocar agenda" does on the
// server. The page is asked again with step=schedule and the parts marked data-book-swap (the kinds,
// the duration, the notice) take the place of the ones here; the button is then not needed.
for (const form of document.querySelectorAll("form[data-book-kinds]")) {
  const schedule = form.querySelector('select[name="schedule"]');
  if (!schedule) continue;
  for (const button of form.querySelectorAll("[data-schedule-refresh]")) button.hidden = true;
  let asked = 0;
  schedule.addEventListener("change", async () => {
    const ticket = ++asked;
    const query = new URLSearchParams(new FormData(form));
    query.set("step", "schedule");
    try {
      const response = await fetch(`${window.location.pathname}?${query}`, { credentials: "same-origin" });
      if (!response.ok || response.redirected || ticket !== asked) return;
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const fresh = page.querySelector("form[data-book-kinds]");
      if (!fresh) return;
      for (const part of form.querySelectorAll("[data-book-swap]")) {
        const other = fresh.querySelector(`[data-book-swap="${part.dataset.bookSwap}"]`);
        if (other) part.replaceWith(document.importNode(other, true));
      }
      for (const select of form.querySelectorAll("[data-kind-durations]")) bindKindDurations(select);
    } catch {
      // Offline or refused: "Ver horários" still sends the form, and the server does the same.
      for (const button of form.querySelectorAll("[data-schedule-refresh]")) button.hidden = false;
    }
  });
}

// Periods: "Vagas" is of a walk-in period, so it folds away (and is not sent) in booked time.
// A form with several periods marks each one with data-period.
// The mode is a group of radios (#161): what counts is the one checked.
for (const control of document.querySelectorAll("[data-period-mode]")) {
  const scope = control.closest("[data-period]") || control.form;
  const only = scope ? [...scope.querySelectorAll("[data-walk-in-only]")] : [];
  if (!only.length) continue;
  const mode = () => {
    if (control.type !== "radio") return control.value;
    const checked = scope.querySelector(`[data-period-mode][name="${control.name}"]:checked`);
    return checked ? checked.value : "";
  };
  const fold = () => {
    const walkIn = mode() === "walk_in";
    for (const part of only) {
      part.hidden = !walkIn;
      for (const input of part.querySelectorAll("input")) input.disabled = !walkIn;
    }
  };
  control.addEventListener("change", fold);
  fold();
}

// Periods: the lines after the first stay folded while empty, until asked for.
for (const group of document.querySelectorAll("[data-period-lines]")) {
  const lines = [...group.querySelectorAll("[data-period-line]")];
  const folded = lines.slice(1).filter(line => line.hasAttribute("data-empty"));
  if (!folded.length) continue;
  for (const line of folded) line.hidden = true;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "btn btn-secondary";
  button.textContent = group.dataset.addLabel || "+";
  const icon = group.querySelector("template[data-add-period-icon]");
  if (icon && group.dataset.addLabel) button.prepend(icon.content.cloneNode(true));
  lines[lines.length - 1].after(button);
  button.addEventListener("click", () => {
    const line = folded.shift();
    line.hidden = false;
    const input = line.querySelector("input");
    if (input) input.focus();
    if (!folded.length) button.remove();
  });
}


// Booking and rescheduling (#130): the submit button says the choice made ("Marcar consulta às 09:30");
// each choice carries the words in data-submit-label, and the server writes them for a choice it already knows.
// A fit-in with a time is booked at that time (#205): while "Encaixe" is ticked with a time typed, the
// button says it (data-fit-in-label, "{time}" replaced), and goes back to the choice once it is not.
// Only the words change (data-slot-text): the icon before them stays.
for (const button of document.querySelectorAll("[data-slot-submit]")) {
  const form = button.form;
  if (!form) continue;
  const words = button.querySelector("[data-slot-text]") || button;
  let chosen = button.dataset.slotLabel || words.textContent;
  const box = form.querySelector("[data-fit-in-toggle]");
  const time = form.querySelector('input[name="fit_in_time"]');
  const fitIn = button.dataset.fitInLabel || "";
  const say = () => {
    const typed = box && box.checked && time && time.value && fitIn;
    words.textContent = typed ? fitIn.replace("{time}", time.value) : chosen;
  };
  form.addEventListener("change", event => {
    const choice = event.target;
    if (choice.name === "slot" && choice.checked && choice.dataset.submitLabel) chosen = choice.dataset.submitLabel;
    say();
  });
  if (time) time.addEventListener("input", say);
}

// Booking (#130): the time of a fit-in shows only while "Encaixe" is ticked; the server checks it either way.
for (const box of document.querySelectorAll("[data-fit-in-toggle]")) {
  const only = box.form && box.form.querySelector("[data-fit-in-only]");
  if (!only) continue;
  const fold = () => {
    only.hidden = !box.checked;
    for (const input of only.querySelectorAll("input")) input.disabled = !box.checked;
  };
  box.addEventListener("change", fold);
  fold();
}

// Reception (#129): the board refreshes in place, without reloading the page. It asks the same
// address again, takes the board of the answer and puts it where the old one was, keeping the
// scroll and the focused link or button; it waits while someone types in a field and while the
// tab is hidden, and says what changed in the polite live region. Without this file the page
// stays as it is until "Atualizar", a plain link to itself. With it, the live status (#319) says
// "Ao vivo" and the time of the board, or "Sem conexão" with the time of the board it still shows.
for (const first of document.querySelectorAll("[data-reception-board]")) {
  const seconds = Math.max(15, Number(first.dataset.refreshSeconds) || 60);
  const announce = document.querySelector("[data-reception-announce]");
  const live = document.querySelector("[data-reception-live]");
  let board = first;
  let summary = board.dataset.summary || "";
  let busy = false;

  const showLive = (fresh, online) => {
    if (!live) return;
    if (fresh) live.replaceChildren(...document.importNode(fresh, true).childNodes);
    const on = live.querySelector("[data-live-on]");
    const off = live.querySelector("[data-live-off]");
    const plain = live.querySelector("[data-live-plain]");
    if (on) on.hidden = !online;
    if (off) off.hidden = online;
    if (plain) plain.hidden = true;
  };

  const typing = () => {
    const active = document.activeElement;
    return Boolean(active && active.closest('input:not([type="hidden"]), select, textarea, [contenteditable]'));
  };
  // A focused link is found again by its address; a button by its form's address and its place in it.
  const placeOf = element => {
    if (!element || !board.contains(element)) return null;
    if (element.matches("a[href]")) return { selector: `a[href="${CSS.escape(element.getAttribute("href"))}"]`, index: 0 };
    const form = element.closest("form[action]");
    if (!form || !element.matches("button")) return null;
    return {
      selector: `form[action="${CSS.escape(form.getAttribute("action"))}"] button`,
      index: [...form.querySelectorAll("button")].indexOf(element),
    };
  };
  const refresh = async asked => {
    if (busy || document.hidden || typing()) return;
    busy = true;
    try {
      const address = window.location.pathname + window.location.search;
      const response = await fetch(address, { credentials: "same-origin", cache: "no-store" });
      // A session that ended answers with the login page: the board stays as it was.
      if (!response.ok || response.redirected) {
        showLive(null, false);
        return;
      }
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const fresh = page.querySelector("[data-reception-board]");
      if (!fresh || typing()) return;
      const place = placeOf(document.activeElement);
      const [x, y] = [window.scrollX, window.scrollY];
      const next = document.importNode(fresh, true);
      board.replaceWith(next);
      board = next;
      window.scrollTo(x, y);
      document.dispatchEvent(new CustomEvent("reception:swapped"));
      if (place) {
        const again = board.querySelectorAll(place.selector)[place.index];
        if (again) again.focus({ preventScroll: true });
      }
      const text = board.dataset.summary || "";
      if (announce && text && (asked || text !== summary)) announce.textContent = text;
      summary = text;
      showLive(page.querySelector("[data-reception-live]"), true);
    } catch {
      // Offline or refused: the board stays, and the live status says since when.
      showLive(null, false);
    } finally {
      busy = false;
    }
  };
  // "Atualizar" lives in the live status, outside the board: one listener for every copy of it.
  document.addEventListener("click", event => {
    const link = event.target.closest("[data-reception-refresh]");
    if (!link) return;
    event.preventDefault();
    refresh(true);
  });
  showLive(null, true);
  window.setInterval(() => refresh(false), seconds * 1000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh(false);
  });
}

// A sort that applies on change (#319): the select of a form marked data-submit-on-change sends the
// form; its button, there for who has no script, steps aside. Delegated, so a board swapped in place
// keeps it.
for (const button of document.querySelectorAll("[data-submit-on-change] [data-submit-fallback]")) button.hidden = true;
document.addEventListener("change", event => {
  const form = event.target.closest("form[data-submit-on-change]");
  if (form && event.target.matches("select")) form.requestSubmit();
});
document.addEventListener("reception:swapped", () => {
  for (const button of document.querySelectorAll("[data-submit-on-change] [data-submit-fallback]")) button.hidden = true;
});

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
