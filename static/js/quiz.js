/* CYBER SAFE AKTOBE — quiz player. The browser never receives the correct answers:
   answers are sent to the server, which grades them and returns the result page URL. */
(function () {
  "use strict";
  const { esc, L, renderVisual, findMockup, phone } = window.CSA;

  const root = document.getElementById("quiz");
  if (!root) return;
  const API = root.dataset.apiBase;
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const HEADERS = { "X-Requested-With": "fetch", "Content-Type": "application/json", "X-CSRFToken": csrfMeta ? csrfMeta.content : "" };
  const $ = (s) => root.querySelector(s);
  const el = {
    dots: $("#qDots"), card: $("#qCard"), prev: $("#qPrev"), next: $("#qNext"), submit: $("#qSubmit"),
    counter: $("#qCounter"), hint: $("#qHint"), error: $("#quizError"), mascot: $("#mascot")
  };

  const state = { data: null, questions: [], index: 0, answers: {}, lang: root.dataset.lang || "ru", saveTimer: null, sending: false };
  const ui = (k) => ((state.data && state.data.ui[state.lang]) || {})[k] || k;

  async function api(path, method, body) {
    const res = await fetch(API + path, {
      method: method || "GET", credentials: "same-origin",
      headers: HEADERS,
      body: body ? JSON.stringify(body) : undefined
    });
    let json = {};
    try { json = await res.json(); } catch (e) { /* empty */ }
    if (!res.ok) { const err = new Error(json.error || res.status); err.status = res.status; throw err; }
    return json;
  }

  const isMulti = (q) => q.multi;
  const answered = (q) => {
    const a = state.answers[q.id];
    return isMulti(q) ? Array.isArray(a) && a.length > 0 : typeof a === "string";
  };

  function selectedSet(q) {
    const a = state.answers[q.id];
    return new Set(Array.isArray(a) ? a : (a ? [a] : []));
  }

  function toggle(q, id) {
    if (isMulti(q)) {
      const s = selectedSet(q);
      if (s.has(id)) s.delete(id); else s.add(id);
      state.answers[q.id] = Array.from(s);
    } else {
      state.answers[q.id] = id;
    }
    saveDraft();
    render();
  }

  function saveDraft() {
    clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(() => {
      api("/quiz/draft", "POST", { answers: state.answers }).catch(() => {});
    }, 600);
  }

  function hintFor(q) {
    if (q.type === "chat_analysis") return ui("tap_messages");
    if (q.type === "find_suspicious") return ui("tap_elements");
    return isMulti(q) ? ui("select_all") : ui("choose_one");
  }

  function answerArea(q) {
    const sel = selectedSet(q);
    if (q.type === "chat_analysis") {
      const msgs = q.options.map((o) =>
        `<button type="button" class="bubble in pick ${sel.has(o.id) ? "is-selected" : ""}" data-option="${esc(o.id)}">` +
        `${esc(L(o.text, state.lang))}</button>`).join("");
      const inner = `<div class="app-header messenger-header"><span class="app-back">‹</span><div class="app-title">` +
        `<div class="app-avatar emoji">${esc((q.chat && q.chat.avatar) || "👤")}</div><div><b>${esc(L(q.chat && q.chat.name, state.lang))}</b></div></div></div>` +
        `<div class="thread chat-bg">${msgs}</div>`;
      return `<div class="q-phone">${phone(inner, "phone-messenger")}</div>`;
    }
    if (q.type === "find_suspicious") {
      return `<div class="q-phone">${findMockup(q.mockup, q.options, state.lang, sel, null)}</div>`;
    }
    return `<div class="options ${isMulti(q) ? "is-multi" : ""}">` + q.options.map((o) =>
      `<button type="button" class="opt ${sel.has(o.id) ? "is-selected" : ""}" data-option="${esc(o.id)}" aria-pressed="${sel.has(o.id)}">` +
      `<span class="opt-check">${isMulti(q) ? (sel.has(o.id) ? "☑" : "☐") : (sel.has(o.id) ? "◉" : "○")}</span>` +
      `${o.icon ? `<span class="opt-icon">${esc(o.icon)}</span>` : ""}<span>${esc(L(o.text, state.lang))}</span></button>`).join("") + `</div>`;
  }

  function render() {
    const q = state.questions[state.index];
    const visual = q.visual ? `<div class="q-visual">${renderVisual(q.visual.mockup, q.visual, state.lang, {})}</div>` : "";
    const scenario = q.scenario ? `<div class="q-scenario">📍 ${esc(L(q.scenario, state.lang))}</div>` : "";
    el.card.innerHTML =
      `<div class="q-head"><span class="q-num">${esc(ui("question"))} ${state.index + 1}</span>` +
      `<span class="q-type type-${esc(q.type)}">${esc(hintFor(q))}</span><span class="q-points">${q.points} ★</span></div>` +
      scenario + `<h2 class="q-prompt">${esc(L(q.prompt, state.lang))}</h2>` +
      `<div class="q-body ${visual ? "has-visual" : ""}">${visual}<div class="q-answers">${answerArea(q)}</div></div>`;
    el.card.querySelectorAll("[data-option]").forEach((b) => b.addEventListener("click", () => toggle(q, b.dataset.option)));

    el.dots.innerHTML = state.questions.map((qq, i) =>
      `<button type="button" class="q-dot ${answered(qq) ? "is-answered" : ""} ${i === state.index ? "is-current" : ""}" data-i="${i}">${i + 1}</button>`).join("");
    el.dots.querySelectorAll(".q-dot").forEach((b) => b.addEventListener("click", () => { state.index = Number(b.dataset.i); render(); }));

    const last = state.index === state.questions.length - 1;
    const allDone = state.questions.every(answered);
    el.prev.disabled = state.index === 0;
    el.next.hidden = last;
    el.next.disabled = !answered(q);
    el.submit.hidden = !last && !allDone;
    el.submit.disabled = !allDone || state.sending;
    el.hint.textContent = allDone ? "" : ui("submit_confirm");
    el.counter.textContent = `${state.index + 1} ${ui("of")} ${state.questions.length}`;
    if (el.mascot) el.mascot.dataset.state = allDone ? "success" : (answered(q) ? "idle" : "thinking");
  }

  async function submit() {
    if (state.sending) return;
    state.sending = true;
    el.submit.disabled = true;
    clearTimeout(state.saveTimer);
    try {
      const r = await api("/quiz/submit", "POST", { answers: state.answers });
      window.location.href = r.result_url;
    } catch (e) {
      state.sending = false;
      el.error.textContent = ui("error");
      el.error.hidden = false;
      render();
    }
  }

  async function init() {
    try {
      const data = await api("/quiz");
      state.data = data;
      state.questions = data.questions;
      state.answers = data.draft || {};
      state.lang = data.lang || state.lang;
      const firstOpen = state.questions.findIndex((q) => !answered(q));
      state.index = firstOpen === -1 ? state.questions.length - 1 : firstOpen;
      el.prev.addEventListener("click", () => { if (state.index > 0) { state.index--; render(); } });
      el.next.addEventListener("click", () => { if (state.index < state.questions.length - 1) { state.index++; render(); } });
      el.submit.addEventListener("click", submit);
      document.querySelectorAll("[data-lang-switch]").forEach((b) => b.addEventListener("click", async (ev) => {
        ev.preventDefault();
        state.lang = b.dataset.langSwitch;
        document.querySelectorAll("[data-lang-switch]").forEach((x) => x.classList.toggle("is-active", x === b));
        root.querySelectorAll("[data-ui]").forEach((n) => { n.textContent = ui(n.dataset.ui); });
        fetch("/api/lang", { method: "POST", credentials: "same-origin",
          headers: HEADERS,
          body: JSON.stringify({ lang: state.lang }) }).catch(() => {});
        render();
      }));
      render();
    } catch (e) {
      el.error.hidden = false; // text is pre-rendered by the server
    }
  }

  init();
})();
