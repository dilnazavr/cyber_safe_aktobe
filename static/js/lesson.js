/* CYBER SAFE AKTOBE — universal scene engine.
   Loads the lesson from the server, plays scenes one by one with narration + synced subtitles,
   sends actions to the server (which decides what is correct) and restores unfinished lessons. */
(function () {
  "use strict";
  const { esc, L, renderVisual } = window.CSA;

  const root = document.getElementById("lesson");
  if (!root) return;
  const API = root.dataset.apiBase; // /api/module/<id>
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const HEADERS = { "X-Requested-With": "fetch", "Content-Type": "application/json", "X-CSRFToken": csrfMeta ? csrfMeta.content : "" };

  const $ = (sel) => root.querySelector(sel);
  const el = {
    stage: $("#stage"), stageWrap: $("#stageWrap"), speaker: $("#speaker"), subs: $("#subs"),
    interaction: $("#interaction"), explain: $("#explain"), mascot: $("#mascot"), tip: $("#mascotTip"),
    progress: $("#progress"), counter: $("#sceneCounter"), prev: $("#btnPrev"), next: $("#btnNext"),
    play: $("#btnPlay"), replay: $("#btnReplay"), mute: $("#btnMute"), volume: $("#volume"),
    autoplay: $("#autoplay"), subsToggle: $("#subsToggle"), audioNote: $("#audioNote"),
    start: $("#startOverlay"), startBtn: $("#btnStart"), done: $("#doneOverlay"),
    quizBtn: $("#btnQuiz"), errorBox: $("#lessonError")
  };

  const store = {
    get(key, fallback) { try { const v = localStorage.getItem("csa." + key); return v === null ? fallback : JSON.parse(v); } catch (e) { return fallback; } },
    set(key, value) { try { localStorage.setItem("csa." + key, JSON.stringify(value)); } catch (e) { /* private mode */ } }
  };

  const state = {
    data: null, scenes: [], index: 0, lang: root.dataset.lang || "ru",
    volume: store.get("volume", 0.9), muted: store.get("muted", false),
    autoplay: store.get("autoplay", true), subsOn: store.get("subs", true),
    busy: false, autoTimer: null, narrationKind: null
  };

  const ui = (key) => ((state.data && state.data.ui[state.lang]) || {})[key] || key;

  async function api(path, method, body) {
    const res = await fetch(API + path, {
      method: method || "GET",
      credentials: "same-origin",
      headers: HEADERS,
      body: body ? JSON.stringify(body) : undefined
    });
    let json = {};
    try { json = await res.json(); } catch (e) { /* empty */ }
    if (!res.ok) { const err = new Error(json.error || String(res.status)); err.status = res.status; err.data = json; throw err; }
    return json;
  }

  function showError() {
    if (el.errorBox) { if (state.data) el.errorBox.textContent = ui("error"); el.errorBox.hidden = false; }
  }

  // ------------------------------------------------------------------------------------------
  // Narrator: one audio at a time, subtitles follow the playback position
  // ------------------------------------------------------------------------------------------
  const narrator = {
    audio: null, timer: null, token: 0, paused: false, segments: [], bounds: [], lastUrl: null, hooks: {},

    computeBounds(segments) {
      const weights = segments.map((s) => s.length + 6);
      const total = weights.reduce((a, b) => a + b, 0) || 1;
      let acc = 0;
      this.bounds = weights.map((w) => (acc += w) / total);
      this.totalChars = segments.join(" ").length;
    },
    segAt(ratio) {
      for (let i = 0; i < this.bounds.length; i++) if (ratio < this.bounds[i]) return i;
      return Math.max(0, this.bounds.length - 1);
    },
    stop() {
      this.token++;
      if (this.audio) { this.audio.pause(); this.audio.removeAttribute("src"); this.audio = null; }
      if (this.timer) { clearInterval(this.timer); this.timer = null; }
      this.paused = false;
      this.hooks.onPlayState && this.hooks.onPlayState(false);
    },
    play(url, segments) {
      this.stop();
      const tok = this.token;
      this.segments = segments || [];
      this.lastUrl = url;
      this.computeBounds(this.segments);
      this.hooks.onStart && this.hooks.onStart();
      this.hooks.onSegment && this.hooks.onSegment(0, false);
      if (!url) { this.hooks.onNoAudio && this.hooks.onNoAudio(); this.fallback(tok); return; }
      const a = new Audio();
      a.preload = "auto";
      a.src = url;
      a.volume = state.volume;
      a.muted = state.muted;
      this.audio = a;
      a.addEventListener("timeupdate", () => {
        if (tok !== this.token || !a.duration) return;
        this.hooks.onSegment(this.segAt(a.currentTime / a.duration), false);
      });
      a.addEventListener("ended", () => { if (tok === this.token) this.finish(tok); });
      a.addEventListener("error", () => {
        if (tok !== this.token) return;
        this.audio = null;
        this.hooks.onNoAudio && this.hooks.onNoAudio();
        this.fallback(tok);
      });
      const p = a.play();
      this.hooks.onPlayState && this.hooks.onPlayState(true);
      if (p && p.catch) {
        p.catch((err) => {
          if (tok !== this.token) return;
          if (err && err.name === "NotAllowedError") { this.paused = true; this.hooks.onPlayState(false); }
        });
      }
    },
    fallback(tok) {
      // No audio file: advance subtitles at reading speed so the scene still "plays".
      const total = Math.max(2000, this.totalChars * 65);
      let elapsed = 0;
      this.hooks.onPlayState && this.hooks.onPlayState(true);
      this.timer = setInterval(() => {
        if (tok !== this.token) return;
        if (this.paused) return;
        elapsed += 100;
        this.hooks.onSegment(this.segAt(elapsed / total), false);
        if (elapsed >= total) { clearInterval(this.timer); this.timer = null; this.finish(tok); }
      }, 100);
    },
    finish(tok) {
      if (tok !== this.token) return;
      this.token++;
      this.audio = null;
      this.hooks.onSegment(this.segments.length - 1, true);
      this.hooks.onPlayState && this.hooks.onPlayState(false);
      this.hooks.onEnd && this.hooks.onEnd();
    },
    toggle() {
      if (this.audio) {
        if (this.audio.paused) { this.audio.play().catch(() => {}); this.paused = false; }
        else { this.audio.pause(); this.paused = true; }
      } else if (this.timer) {
        this.paused = !this.paused;
      } else {
        return false; // nothing playing: caller will replay
      }
      this.hooks.onPlayState(!this.paused);
      return true;
    },
    setVolume(v) { if (this.audio) this.audio.volume = v; },
    setMuted(m) { if (this.audio) this.audio.muted = m; }
  };

  narrator.hooks = {
    onStart() {
      el.mascot.classList.add("is-talking");
      el.audioNote.hidden = true;
    },
    onSegment(i, finished) {
      const spans = el.subs.querySelectorAll(".seg");
      spans.forEach((s, j) => {
        s.classList.toggle("is-active", j === i && !finished);
        s.classList.toggle("is-past", j < i || finished);
      });
    },
    onPlayState(playing) {
      el.play.classList.toggle("is-playing", playing);
      el.play.setAttribute("aria-label", playing ? ui("pause") : ui("play"));
      el.play.title = playing ? ui("pause") : ui("play");
      if (!playing) el.mascot.classList.remove("is-talking");
      else el.mascot.classList.add("is-talking");
    },
    onNoAudio() {
      el.audioNote.textContent = ui("audio_unavailable");
      el.audioNote.hidden = false;
    },
    onEnd() {
      el.mascot.classList.remove("is-talking");
      const sc = current();
      if (state.narrationKind === "scene" && state.autoplay && sc && !sc.interaction &&
          sc.transition && sc.transition.auto_next && state.index < state.scenes.length - 1) {
        clearTimeout(state.autoTimer);
        state.autoTimer = setTimeout(() => goNext(), sc.transition.delay_ms || 1200);
      }
    }
  };

  // ------------------------------------------------------------------------------------------
  // Rendering
  // ------------------------------------------------------------------------------------------
  const current = () => state.scenes[state.index];

  function setSubs(segments) {
    el.subs.innerHTML = (segments || []).map((s) => `<span class="seg">${esc(s)}</span>`).join(" ");
    el.subs.classList.toggle("is-hidden", !state.subsOn);
  }

  function setMascot(sc, override) {
    const m = sc.mascot || {};
    el.mascot.dataset.state = override || m.state || "idle";
    const tip = m.tip ? L(m.tip, state.lang) : "";
    el.tip.textContent = tip;
    el.tip.hidden = !tip;
  }

  function speakerName(sc) {
    const sp = state.data.speakers[sc.speaker];
    return sp ? L(sp, state.lang) : "";
  }

  function linkOption(sc) {
    const inter = sc.interaction;
    if (!inter || inter.kind !== "choice") return null;
    return (inter.options || []).find((o) => o.is_link) || null;
  }

  function renderStage(sc, fx, dir) {
    const tapLocked = sc.interaction && sc.interaction.kind === "tap" && !sc.done;
    const ctx = {
      characters: state.data.characters,
      image: sc.image,
      locked: tapLocked,
      linkClickable: !!linkOption(sc) && !sc.done
    };
    const deco = sc.type === "character" ? "" : `<img class="stage-deco" src="${esc(sc.image)}" alt="" aria-hidden="true">`;
    let phish = "";
    const lo = linkOption(sc);
    if (sc.done && sc.result && lo && sc.result.answer === lo.id) {
      phish = `<div class="phish-overlay"><div class="phish-icon">🎣</div><p>${esc(ui("phish_stop"))}</p></div>`;
    }
    el.stage.className = `stage type-${sc.type}`;
    el.stage.innerHTML = `${deco}<div class="stage-inner">${renderVisual(sc.type, sc.visual, state.lang, ctx)}</div>${phish}`;
    if (fx !== "none") {
      el.stage.classList.add(`fx-${fx || "fade"}`, `dir-${dir || "next"}`);
      void el.stage.offsetWidth; // restart CSS animation
      el.stage.classList.add("is-in");
    }
    el.stage.querySelectorAll("[data-tap-open]").forEach((b) => b.addEventListener("click", () => doTap(sc)));
    el.stage.querySelectorAll("[data-link-click]").forEach((b) => b.addEventListener("click", () => {
      const opt = linkOption(sc);
      if (opt) doChoice(sc, opt.id);
    }));
  }

  function renderInteraction(sc) {
    const inter = sc.interaction;
    el.explain.hidden = true;
    el.explain.innerHTML = "";
    if (!inter) { el.interaction.innerHTML = ""; el.interaction.hidden = true; return; }
    el.interaction.hidden = false;
    const prompt = `<div class="inter-prompt">${esc(L(inter.prompt, state.lang))}</div>`;
    if (inter.kind === "choice") {
      el.interaction.innerHTML = prompt + `<div class="options">` + inter.options.map((o) =>
        `<button type="button" class="opt ${o.is_link ? "opt-link" : ""}" data-id="${esc(o.id)}">` +
        `<span class="opt-icon">${esc(o.icon)}</span><span>${esc(L(o.text, state.lang))}</span></button>`).join("") + `</div>`;
      el.interaction.querySelectorAll(".opt").forEach((b) => b.addEventListener("click", () => doChoice(sc, b.dataset.id)));
    } else if (inter.kind === "tap") {
      el.interaction.innerHTML = prompt +
        `<button type="button" class="btn btn-primary btn-tap">👆 ${esc(L(inter.button, state.lang))}</button>`;
      el.interaction.querySelector(".btn-tap").addEventListener("click", () => doTap(sc));
    } else if (inter.kind === "find") {
      el.interaction.innerHTML = prompt + `<div class="chips">` + inter.items.map((it) =>
        `<button type="button" class="chip" data-id="${esc(it.id)}" aria-pressed="false">` +
        `<span class="chip-icon">${esc(it.icon)}</span><span>${esc(L(it.text, state.lang))}</span></button>`).join("") +
        `</div><button type="button" class="btn btn-primary btn-check" disabled>${esc(ui("check"))}</button>`;
      const check = el.interaction.querySelector(".btn-check");
      el.interaction.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => {
        if (sc.done) return;
        const on = c.getAttribute("aria-pressed") !== "true";
        c.setAttribute("aria-pressed", String(on));
        c.classList.toggle("is-selected", on);
        check.disabled = !el.interaction.querySelector(".chip.is-selected");
      }));
      check.addEventListener("click", () => {
        const chosen = Array.from(el.interaction.querySelectorAll(".chip.is-selected")).map((c) => c.dataset.id);
        doFind(sc, chosen);
      });
    }
  }

  function applyResult(sc, r, fresh) {
    const inter = sc.interaction;
    let verdict = "";
    if (inter.kind === "choice") {
      el.interaction.querySelectorAll(".opt").forEach((b) => {
        b.disabled = true;
        if (r.correct_ids.indexOf(b.dataset.id) !== -1) b.classList.add("is-correct");
        else if (b.dataset.id === r.answer) b.classList.add("is-wrong");
      });
      verdict = r.correct ? `✅ ${ui("correct")}` : `❌ ${ui("wrong")}`;
    } else if (inter.kind === "tap") {
      const b = el.interaction.querySelector(".btn-tap");
      if (b) b.remove();
    } else if (inter.kind === "find") {
      const chosen = new Set(r.answer || []);
      let found = 0, missed = 0, extra = 0;
      el.interaction.querySelectorAll(".chip").forEach((c) => {
        c.disabled = true;
        const id = c.dataset.id, right = r.correct_ids.indexOf(id) !== -1, sel = chosen.has(id);
        c.classList.remove("is-selected");
        if (right && sel) { c.classList.add("is-found"); found++; }
        else if (right) { c.classList.add("is-missed"); missed++; }
        else if (sel) { c.classList.add("is-extra"); extra++; }
      });
      const check = el.interaction.querySelector(".btn-check");
      if (check) check.remove();
      verdict = (r.correct ? "✅ " : "🔎 ") + `${ui("found")}: ${found}` +
        (missed ? ` · ${ui("missed")}: ${missed}` : "") + (extra ? ` · ${ui("extra")}: ${extra}` : "");
    }
    const text = r.explanation ? L(r.explanation, state.lang) : "";
    if (verdict || text) {
      el.explain.innerHTML = (verdict ? `<div class="explain-verdict ${r.correct === false ? "is-wrong" : "is-right"}">${esc(verdict)}</div>` : "") +
        (text ? `<div class="explain-title">💡 ${esc(ui("explanation"))}</div><p>${esc(text)}</p>` : "");
      el.explain.hidden = false;
    }
    setMascot(sc, r.correct === false ? "warning" : "success");

    // Narration that belongs to the action
    if (r.text) { sc.text = r.text; sc.subtitles = r.subtitles; sc.audio = r.audio; }
    if (fresh) {
      if (r.text) {
        playScene(sc);
      } else if (r.explanation && r.explanation_subtitles && r.explanation_audio) {
        // Only explanations that have a recording are "played"; text-only ones stay in the explanation box.
        state.narrationKind = "explain";
        el.speaker.parentElement.hidden = false;
        el.speaker.textContent = speakerName({ speaker: "narrator" });
        setSubs(r.explanation_subtitles[state.lang]);
        narrator.play(r.explanation_audio ? r.explanation_audio[state.lang] : null, r.explanation_subtitles[state.lang]);
      }
    }
    updateNav();
    updateProgress();
  }

  function playScene(sc) {
    if (!sc.text) return;
    state.narrationKind = "scene";
    el.speaker.parentElement.hidden = false;
    el.speaker.textContent = speakerName(sc);
    setSubs(sc.subtitles[state.lang]);
    narrator.play(sc.audio ? sc.audio[state.lang] : null, sc.subtitles[state.lang]);
  }

  function prefetch(i) {
    const sc = state.scenes[i];
    if (!sc || !sc.audio || !sc.audio[state.lang]) return;
    const a = new Audio();
    a.preload = "auto";
    a.src = sc.audio[state.lang];
  }

  function showScene(i, dir) {
    clearTimeout(state.autoTimer);
    narrator.stop();
    state.index = i;
    const sc = current();
    const fx = dir === "none" ? "none" : ((sc.transition && sc.transition.effect) || "fade");
    renderStage(sc, fx, dir);
    el.speaker.textContent = sc.text ? speakerName(sc) : "";
    if (sc.text) setSubs(sc.subtitles[state.lang]);
    else setSubs([]);
    el.speaker.parentElement.hidden = !sc.text;
    renderInteraction(sc);
    setMascot(sc);
    if (sc.done && sc.result) applyResult(sc, sc.result, false);
    if (sc.interaction && !sc.done && window.innerWidth < 760) {
      // On phones the task panel is below the stage: bring it into view.
      setTimeout(() => el.interaction.scrollIntoView({ behavior: "smooth", block: "center" }), 900);
    }
    el.audioNote.hidden = true;
    updateNav();
    updateProgress();
    api(`/scene/${sc.id}/view`, "POST", {}).then(() => {
      sc.viewed = true;
      if (!sc.interaction) sc.done = true;
      updateNav();
      updateProgress();
    }).catch(showError);
    if (!sc.interaction) sc.done = true; // optimistic for navigation; server confirms above
    if (sc.text && (sc.audio_trigger !== "after_action" || sc.done)) playScene(sc);
    prefetch(i + 1);
  }

  function frontier() {
    for (let i = 0; i < state.scenes.length; i++) {
      const sc = state.scenes[i];
      if (!sc.viewed || !sc.done) return i;
    }
    return state.scenes.length - 1;
  }

  function updateNav() {
    const sc = current();
    const last = state.index === state.scenes.length - 1;
    el.prev.disabled = state.index === 0;
    el.next.disabled = !!(sc.interaction && !sc.done);
    el.next.querySelector(".label").textContent = last ? ui("finish") : ui("next");
    el.counter.textContent = `${state.index + 1} / ${state.scenes.length}`;
  }

  function updateProgress() {
    const reach = frontier();
    el.progress.innerHTML = state.scenes.map((sc, i) => {
      const cls = ["seg-dot"];
      if (sc.viewed && sc.done) cls.push("is-done");
      if (sc.interaction) cls.push("is-interactive");
      if (i === state.index) cls.push("is-current");
      return `<button type="button" class="${cls.join(" ")}" data-i="${i}" ${i > reach ? "disabled" : ""} ` +
        `aria-label="${i + 1}"></button>`;
    }).join("");
    el.progress.querySelectorAll(".seg-dot").forEach((b) => b.addEventListener("click", () => {
      const i = Number(b.dataset.i);
      if (i !== state.index) showScene(i, i > state.index ? "next" : "prev");
    }));
  }

  // ------------------------------------------------------------------------------------------
  // Actions (the server decides what is correct)
  // ------------------------------------------------------------------------------------------
  async function interact(sc, answer) {
    if (state.busy || sc.done) return;
    state.busy = true;
    el.mascot.dataset.state = "thinking";
    try {
      const r = await api(`/scene/${sc.id}/interact`, "POST", { answer: answer });
      sc.done = true;
      sc.viewed = true;
      sc.result = r;
      if (current() === sc) {
        if (sc.interaction.kind === "tap" || linkOption(sc)) renderStage(sc, "none");
        applyResult(sc, r, true);
      }
    } catch (e) {
      showError();
    } finally {
      state.busy = false;
    }
  }
  const doChoice = (sc, id) => interact(sc, id);
  const doTap = (sc) => interact(sc, "opened");
  const doFind = (sc, ids) => { if (ids.length) interact(sc, ids); };

  function goNext() {
    const sc = current();
    if (sc.interaction && !sc.done) return;
    if (state.index < state.scenes.length - 1) showScene(state.index + 1, "next");
    else complete();
  }

  async function complete() {
    narrator.stop();
    try {
      await api("/complete", "POST", {});
      el.mascot.dataset.state = "success";
      el.done.hidden = false;
      el.quizBtn.focus();
    } catch (e) {
      if (e.status === 409) {
        showScene(frontier(), "prev");
      } else {
        showError();
      }
    }
  }

  // ------------------------------------------------------------------------------------------
  // Controls
  // ------------------------------------------------------------------------------------------
  function applyUi() {
    document.documentElement.lang = state.lang === "kk" ? "kk" : "ru";
    root.querySelectorAll("[data-ui]").forEach((n) => { n.textContent = ui(n.dataset.ui); });
    root.querySelectorAll("[data-ui-title]").forEach((n) => { n.title = ui(n.dataset.uiTitle); n.setAttribute("aria-label", ui(n.dataset.uiTitle)); });
    root.querySelectorAll("[data-l]").forEach((n) => {
      try { n.textContent = L(JSON.parse(n.dataset.l), state.lang); } catch (e) { /* ignore */ }
    });
    document.querySelectorAll("[data-lang-switch]").forEach((b) => b.classList.toggle("is-active", b.dataset.langSwitch === state.lang));
    el.mute.classList.toggle("is-muted", state.muted);
    el.mute.title = state.muted ? ui("unmute") : ui("mute");
  }

  function bindControls() {
    el.prev.addEventListener("click", () => { if (state.index > 0) showScene(state.index - 1, "prev"); });
    el.next.addEventListener("click", goNext);
    el.play.addEventListener("click", () => {
      if (!narrator.toggle()) {
        if (state.narrationKind === "explain" && current().result) applyResult(current(), current().result, true);
        else playScene(current());
      }
    });
    el.replay.addEventListener("click", () => {
      const sc = current();
      if (state.narrationKind === "explain" && sc.result) applyResult(sc, sc.result, true);
      else playScene(sc);
    });
    el.volume.value = String(Math.round(state.volume * 100));
    el.volume.addEventListener("input", () => {
      state.volume = Number(el.volume.value) / 100;
      store.set("volume", state.volume);
      narrator.setVolume(state.volume);
      if (state.muted && state.volume > 0) { state.muted = false; store.set("muted", false); narrator.setMuted(false); applyUi(); }
    });
    el.mute.addEventListener("click", () => {
      state.muted = !state.muted;
      store.set("muted", state.muted);
      narrator.setMuted(state.muted);
      applyUi();
    });
    el.autoplay.checked = state.autoplay;
    el.autoplay.addEventListener("change", () => { state.autoplay = el.autoplay.checked; store.set("autoplay", state.autoplay); });
    el.subsToggle.checked = state.subsOn;
    el.subsToggle.addEventListener("change", () => {
      state.subsOn = el.subsToggle.checked;
      store.set("subs", state.subsOn);
      el.subs.classList.toggle("is-hidden", !state.subsOn);
    });
    document.querySelectorAll("[data-lang-switch]").forEach((b) => b.addEventListener("click", async (ev) => {
      ev.preventDefault();
      const code = b.dataset.langSwitch;
      if (code === state.lang) return;
      try {
        await fetch("/api/lang", {
          method: "POST", credentials: "same-origin",
          headers: HEADERS,
          body: JSON.stringify({ lang: code })
        });
      } catch (e) { /* the switch still works for this page */ }
      state.lang = code;
      applyUi();
      if (el.start.hidden) showScene(state.index, "none");
    }));
    document.addEventListener("keydown", (ev) => {
      if (!el.start.hidden || !el.done.hidden) return;
      const tag = (ev.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea") return;
      if (ev.key === "ArrowRight" && !el.next.disabled) goNext();
      else if (ev.key === "ArrowLeft" && !el.prev.disabled) showScene(state.index - 1, "prev");
      else if (ev.key === " " && tag !== "button") { ev.preventDefault(); el.play.click(); }
    });
    el.startBtn.addEventListener("click", () => {
      el.start.hidden = true;
      showScene(state.index, "next");
    });
    el.quizBtn.addEventListener("click", () => { window.location.href = state.data.quiz_url; });
  }

  async function init() {
    try {
      const data = await api("/lesson");
      state.data = data;
      state.scenes = data.scenes;
      state.lang = data.lang || state.lang;
      // Resume where the student stopped, but never beyond the first unfinished scene.
      state.index = Math.min(data.current_index || 0, frontier());
      if (state.index >= state.scenes.length) state.index = 0;
      applyUi();
      bindControls();
      el.startBtn.disabled = false;
      if (state.index > 0) {
        const resume = root.querySelector("[data-resume-note]");
        if (resume) { resume.hidden = false; resume.querySelector("b").textContent = `${state.index + 1} / ${state.scenes.length}`; }
      }
      el.mascot.dataset.state = "greeting";
    } catch (e) {
      showError();
    }
  }

  init();
})();
