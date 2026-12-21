// Landing page do Medvita. Sem este arquivo a página mostra tudo; ele move a recepção, marca as
// horas do dia, sela o atendimento de exemplo, soma o prato e inclui o Nutri nos dois planos.
(() => {
  "use strict";
  const root = document.documentElement;
  root.classList.add("js");
  const one = (selector, from = document) => from.querySelector(selector);
  const all = (selector, from = document) => [...from.querySelectorAll(selector)];
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const clock = (minutes) =>
    `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;

  // ---------------------------------------------------------------- a recepção em movimento
  const board = one("[data-board]");
  if (board) {
    const STATES = [
      ["Confirmada", "", null],
      ["Paciente chegou", "warn", "chegou"],
      ["Em atendimento", "progress", "entrou em atendimento"],
      ["Realizada", "done", "teve o atendimento assinado"],
      ["Realizada", "done", "pagou, recibo emitido"],
    ];
    const FIRST = 474;
    const LAST = 652;
    const rows = all("[data-row]", board).map((row) => ({
      row,
      name: one("b", row).textContent,
      pill: one("[data-pill]", row),
      steps: row.dataset.steps.split(",").map(Number),
      state: -1,
    }));
    const pause = one("[data-board-pause]", board);
    let now = 526;
    let timer = null;
    let seen = true;
    let stopped = calm;

    const draw = (quiet) => {
      one("[data-board-clock]", board).textContent = clock(now);
      const counts = { arrived: 0, progress: 0, done: 0 };
      for (const item of rows) {
        const state = item.steps.filter((minute) => minute <= now).length;
        if (state !== item.state) {
          const [label, tone, said] = STATES[state];
          item.pill.textContent = label;
          item.pill.className = `pill ${tone}`;
          item.state = state;
          if (!quiet && said) {
            one("[data-board-log]", board).textContent = `${clock(now)} · ${item.name} ${said}`;
            item.row.classList.add("changed");
            setTimeout(() => item.row.classList.remove("changed"), 1100);
          }
        }
        if (state === 1) counts.arrived += 1;
        if (state === 2) counts.progress += 1;
        if (state > 2) counts.done += 1;
      }
      for (const [key, value] of Object.entries(counts)) one(`[data-count="${key}"]`, board).textContent = value;
    };
    const tick = () => {
      now += 1;
      if (now > LAST) {
        now = FIRST;
        one("[data-board-log]", board).textContent = `${clock(now)} · A recepção abriu`;
        draw(true);
      } else draw(false);
    };
    const run = () => {
      clearInterval(timer);
      timer = !stopped && seen && !document.hidden ? setInterval(tick, 260) : null;
      pause.textContent = stopped ? "Continuar" : "Pausar";
    };
    pause.hidden = false;
    pause.addEventListener("click", () => {
      stopped = !stopped;
      run();
    });
    document.addEventListener("visibilitychange", run);
    new IntersectionObserver(([entry]) => {
      seen = entry.isIntersecting;
      run();
    }).observe(board);
    draw(true);
    run();
  }

  // ---------------------------------------------------------------- o relógio do dia
  const big = one("[data-clock]");
  if (big) {
    big.hidden = false;
    const scenes = all("[data-scene]");
    const show = (scene) => {
      const [hours, minutes] = scene.dataset.scene.split(":").map(Number);
      one("[data-clock-time]").textContent = scene.dataset.scene;
      one("[data-clock-label]").textContent = scene.dataset.label;
      const part = Math.min(1, Math.max(0, (hours * 60 + minutes - 470) / 620));
      one("[data-clock-fill]").style.width = `${part * 100}%`;
    };
    let waiting = false;
    const place = () => {
      waiting = false;
      const line = innerHeight * 0.45;
      show(scenes.filter((scene) => scene.getBoundingClientRect().top <= line).pop() || scenes[0]);
    };
    addEventListener("scroll", () => {
      if (!waiting) {
        waiting = true;
        requestAnimationFrame(place);
      }
    }, { passive: true });
    place();
  }

  // ---------------------------------------------------------------- o atendimento selado
  // SHA-256 escrito aqui: numa página isolada, crypto.subtle pode não existir.
  const sha256 = (text) => {
    const primes = [];
    for (let n = 2; primes.length < 64; n += 1) if (primes.every((prime) => n % prime)) primes.push(n);
    const part = (value) => ((value - Math.floor(value)) * 2 ** 32) | 0;
    const K = primes.map((prime) => part(Math.cbrt(prime)));
    const H = primes.slice(0, 8).map((prime) => part(Math.sqrt(prime)));
    const bytes = [...new TextEncoder().encode(text)];
    const size = bytes.length * 8;
    bytes.push(128);
    while (bytes.length % 64 !== 56) bytes.push(0);
    for (let shift = 56; shift >= 0; shift -= 8) bytes.push(Math.floor(size / 2 ** shift) & 255);
    const turn = (value, by) => (value >>> by) | (value << (32 - by));
    for (let at = 0; at < bytes.length; at += 64) {
      const w = [];
      for (let i = 0; i < 64; i += 1) {
        if (i < 16) {
          const j = at + i * 4;
          w[i] = (bytes[j] << 24) | (bytes[j + 1] << 16) | (bytes[j + 2] << 8) | bytes[j + 3];
        } else {
          const a = turn(w[i - 15], 7) ^ turn(w[i - 15], 18) ^ (w[i - 15] >>> 3);
          const b = turn(w[i - 2], 17) ^ turn(w[i - 2], 19) ^ (w[i - 2] >>> 10);
          w[i] = (w[i - 16] + a + w[i - 7] + b) | 0;
        }
      }
      let [a, b, c, d, e, f, g, h] = H;
      for (let i = 0; i < 64; i += 1) {
        const x = (h + (turn(e, 6) ^ turn(e, 11) ^ turn(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
        const y = ((turn(a, 2) ^ turn(a, 13) ^ turn(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) | 0;
        [h, g, f, e, d, c, b, a] = [g, f, e, (d + x) | 0, c, b, a, (x + y) | 0];
      }
      [a, b, c, d, e, f, g, h].forEach((value, i) => { H[i] = (H[i] + value) | 0; });
    }
    return H.map((value) => (value >>> 0).toString(16).padStart(8, "0")).join("");
  };

  const seal = one("[data-seal]");
  if (seal) {
    const text = one("[data-seal-text]", seal);
    const extra = one("[data-addendum-text]", seal);
    const sign = one("[data-seal-sign]", seal);
    const reset = one("[data-seal-reset]", seal);
    const say = one("[data-seal-say]", seal);
    const original = text.value;
    const tell = (message, refused = false) => {
      say.textContent = message;
      say.classList.toggle("no", refused);
    };
    const refuse = (event) => {
      if (!event.target.readOnly || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key.length !== 1 && event.key !== "Backspace" && event.key !== "Delete" && event.key !== "Enter") return;
      event.preventDefault();
      tell("Este texto está assinado e não muda mais. Escreva a correção no adendo.", true);
      seal.classList.remove("refused");
      void seal.offsetWidth;
      seal.classList.add("refused");
    };
    text.addEventListener("keydown", refuse);
    extra.addEventListener("keydown", refuse);
    one("[data-seal-actions]", seal).hidden = false;
    sign.addEventListener("click", () => {
      if (!text.readOnly) {
        if (!text.value.trim()) return tell("Escreva a evolução antes de assinar.", true);
        text.readOnly = true;
        one("[data-seal-hash]", seal).textContent = `Resumo SHA-256 ${sha256(text.value)}`;
        one("[data-seal-line]", seal).hidden = false;
        one("[data-addendum]", seal).hidden = false;
        reset.hidden = false;
        sign.textContent = "Assinar adendo";
        return tell("Atendimento selado. Tente mudar o texto acima.");
      }
      if (!extra.value.trim()) {
        extra.focus();
        return tell("Escreva o adendo antes de assinar.", true);
      }
      extra.readOnly = true;
      one("[data-addendum-hash]", seal).textContent = `Resumo SHA-256 ${sha256(extra.value)}`;
      one("[data-addendum-line]", seal).hidden = false;
      sign.hidden = true;
      return tell("O original continua inteiro, com o adendo ao lado.");
    });
    reset.addEventListener("click", () => {
      text.readOnly = extra.readOnly = false;
      text.value = original;
      extra.value = "";
      for (const name of ["[data-seal-line]", "[data-addendum]", "[data-addendum-line]"]) one(name, seal).hidden = true;
      reset.hidden = true;
      sign.hidden = false;
      sign.textContent = "Assinar atendimento";
      tell("");
      text.focus();
    });
  }

  // ---------------------------------------------------------------- o prato
  const plate = one("[data-plate]");
  if (plate) {
    const foods = all("[data-food]", plate);
    const sum = () => {
      const totals = { kcal: 0, p: 0, c: 0, f: 0, b: 0 };
      const chosen = foods.filter((food) => food.getAttribute("aria-pressed") === "true");
      const weight = chosen.reduce((total, food) => total + Number(food.dataset.grams), 0);
      const slices = [];
      let from = 0;
      for (const food of chosen) {
        const grams = Number(food.dataset.grams);
        food.dataset.food.split(",").map(Number).forEach((value, i) => {
          totals[Object.keys(totals)[i]] += (value * grams) / 100;
        });
        const to = from + (grams / weight) * 100;
        slices.push(`${food.dataset.color} ${from}% ${to}%`);
        from = to;
      }
      for (const [key, value] of Object.entries(totals)) one(`[data-sum="${key}"]`, plate).textContent = Math.round(value);
      one("[data-plate-dish]", plate).style.background = slices.length ? `conic-gradient(${slices.join(",")})` : "#e2e8f0";
    };
    for (const food of foods) {
      food.addEventListener("click", () => {
        food.setAttribute("aria-pressed", String(food.getAttribute("aria-pressed") !== "true"));
        sum();
      });
    }
  }

  // ---------------------------------------------------------------- o Nutri nos planos
  const row = one("[data-nutri-switch]");
  if (row) {
    const toggle = one("[data-nutri-toggle]", row);
    const plans = one("[data-plans]");
    const apply = (on) => {
      toggle.setAttribute("aria-checked", String(on));
      all("[data-plain]", plans).forEach((link) => { link.hidden = on; });
      all("[data-extra]", plans).forEach((link) => { link.hidden = !on; });
      all("[data-nutri-price]", plans).forEach((line) => { line.hidden = !on; });
    };
    toggle.addEventListener("click", () => apply(toggle.getAttribute("aria-checked") !== "true"));
    row.hidden = false;
    apply(false);
  }
})();
