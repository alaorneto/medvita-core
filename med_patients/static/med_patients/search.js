// Optional (#351): every search of the suite works without this file (Enter or the magnifier sends the form).
// A <form method="post" data-live-search="<region id>"> is sent as the person types: a pause of 300 ms, from two
// characters or with the field emptied, by POST with the form's own CSRF token, so the term never goes into the URL.
// The page that comes back is the same page the form would give; its region with that id replaces this one.
// - Choosing a record (the region holds the results under the field): ArrowDown goes from the field to the first
//   result, ArrowUp and ArrowDown move between them, Escape goes back to the field (a second Escape empties it).
// - Filtering the table below: the same swap, and a change of a select or a date of the form sends it too.
// The status line under the field tells the screen reader that the results changed, never the term.

const WAIT = 300;
const READY = "liveSearchReady";

function region(form) {
  return document.getElementById(form.dataset.liveSearch);
}

function options(form) {
  const box = region(form);
  if (!box) return [];
  return [...box.querySelectorAll("[data-live-option], tbody a[href], tbody button:not([disabled])")].filter(
    (element) => element.offsetParent !== null || element.getClientRects().length,
  );
}

function say(form) {
  // The words come translated from the page (data-done); the status never repeats the term.
  const status = form.querySelector("[data-live-search-status]");
  if (status) status.textContent = status.dataset.done || "";
}

function wire(form) {
  if (form.dataset[READY]) return;
  form.dataset[READY] = "1";
  const input = form.querySelector("[data-live-search-input]");
  if (!input || !window.fetch || !window.DOMParser) return;
  let timer = 0;
  let pending = null;
  let last = input.value.trim();

  const send = async () => {
    const term = input.value.trim();
    if (term.length === 1) return;
    last = term;
    if (pending) pending.abort();
    pending = new AbortController();
    const box = region(form);
    if (box) box.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(form.getAttribute("action") || window.location.href, {
        method: "POST",
        body: new FormData(form),
        credentials: "same-origin",
        headers: { Accept: "text/html" },
        signal: pending.signal,
      });
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const fresh = page.getElementById(form.dataset.liveSearch);
      const current = region(form);
      if (fresh && current) {
        current.replaceWith(document.importNode(fresh, true));
        say(form);
      }
    } catch (error) {
      if (error && error.name === "AbortError") return;
      // Offline or the session ended: Enter still sends the form.
    } finally {
      const now = region(form);
      if (now) now.removeAttribute("aria-busy");
    }
  };

  const soon = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => {
      if (input.value.trim() !== last) send();
    }, WAIT);
  };

  input.addEventListener("input", soon);
  for (const other of form.querySelectorAll("select, input[type=date]")) other.addEventListener("change", () => send());

  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") {
      const first = options(form)[0];
      if (first) {
        event.preventDefault();
        first.focus();
      }
    } else if (event.key === "Escape" && input.value) {
      event.preventDefault();
      input.value = "";
      send();
    } else if (event.key === "Enter") {
      // Enter sends now, without waiting for the pause; the page still answers without the script.
      window.clearTimeout(timer);
      if (form.dataset.liveSearchEnter !== "submit") {
        event.preventDefault();
        send();
      }
    }
  });

  document.addEventListener("keydown", (event) => {
    const list = options(form);
    const index = list.indexOf(document.activeElement);
    if (index === -1) return;
    if (event.key === "ArrowDown" && index < list.length - 1) {
      event.preventDefault();
      list[index + 1].focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      (index === 0 ? input : list[index - 1]).focus();
    } else if (event.key === "Escape") {
      event.preventDefault();
      input.focus();
    }
  });
}

for (const form of document.querySelectorAll("form[data-live-search]")) wire(form);
