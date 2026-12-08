/* CYBER SAFE AKTOBE — scene renderers shared by the lesson engine and the quiz.
   Every renderer returns an HTML string built from game_content.json data (always escaped). */
(function () {
  "use strict";

  const esc = (s) => String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");

  const L = (obj, lang) => {
    if (obj == null) return "";
    if (typeof obj === "string") return obj;
    return obj[lang] || obj.ru || "";
  };

  // Labels of the fake phone interfaces (interface chrome, not lesson content).
  const MOCK = {
    ru: {
      incoming: "Входящий звонок", talking: "Идёт разговор", decline: "Отклонить", accept: "Ответить",
      suspicious: "Подозрительно", messages: "Сообщения", now: "сейчас", today: "Сегодня",
      new_sms: "Новое сообщение", new_notice: "Новое уведомление банка", tap_open: "Нажми, чтобы открыть",
      balance: "Баланс", last_op: "Последняя операция", pay: "Продолжить", allow: "Разрешить", deny: "Запретить",
      offline: "Не удаётся открыть сайт", offline_sub: "Страница больше не существует",
      not_secure: "Не защищено", rule: "Правило безопасности", important: "Внимание!", seller: "Продавец",
      write: "Написать продавцу", online: "в сети", bank: "Мой банк", blocked: "Карта заблокирована",
      remember: "Запомни", install: "Установка приложения", source: "Источник", cancel: "Отмена",
      notice: "Уведомление", installing: "Установить", from: "От"
    },
    kk: {
      incoming: "Кіріс қоңырау", talking: "Сөйлесу жүріп жатыр", decline: "Қабылдамау", accept: "Жауап беру",
      suspicious: "Күдікті", messages: "Хабарламалар", now: "қазір", today: "Бүгін",
      new_sms: "Жаңа хабарлама", new_notice: "Банктің жаңа хабарламасы", tap_open: "Ашу үшін бас",
      balance: "Баланс", last_op: "Соңғы операция", pay: "Жалғастыру", allow: "Рұқсат беру", deny: "Тыйым салу",
      offline: "Сайт ашылмайды", offline_sub: "Бұл бет енді жоқ",
      not_secure: "Қорғалмаған", rule: "Қауіпсіздік ережесі", important: "Назар аударыңыз!", seller: "Сатушы",
      write: "Сатушыға жазу", online: "желіде", bank: "Менің банкім", blocked: "Карта бұғатталды",
      remember: "Есте сақта", install: "Қосымшаны орнату", source: "Дереккөз", cancel: "Болдырмау",
      notice: "Хабарлама", installing: "Орнату", from: "Кімнен"
    }
  };
  const M = (lang, key) => (MOCK[lang] || MOCK.ru)[key] || key;

  function phone(inner, extraClass) {
    return `<div class="phone ${extraClass || ""}"><div class="phone-notch"></div>` +
      `<div class="phone-status"><span>9:41</span><span class="phone-icons">▂▄▆ ◔</span></div>` +
      `<div class="phone-screen">${inner}</div><div class="phone-home"></div></div>`;
  }

  function dangerBadge(v, lang) {
    return v && v.danger ? `<span class="danger-badge">⚠ ${esc(M(lang, "suspicious"))}</span>` : "";
  }

  function linkHtml(url, clickable) {
    if (!url) return "";
    return clickable
      ? `<button type="button" class="fake-link" data-link-click="1">🔗 ${esc(url)}</button>`
      : `<span class="fake-link is-static">🔗 ${esc(url)}</span>`;
  }

  // ---- individual screens -------------------------------------------------------------

  function character(v, lang, ctx) {
    const ch = (ctx.characters || {})[v.character] || {};
    const name = L(ch.name, lang);
    const thought = v.thought ? `<div class="thought-bubble">${esc(L(v.thought, lang))}</div>` : "";
    const moodIcon = { calm: "🙂", happy: "😃", worried: "😟", shocked: "😱", thinking: "🤔" }[v.mood] || "";
    return `<div class="char-scene mood-${esc(v.mood || "calm")}">` +
      `<div class="char-glow"></div>${thought}` +
      `<img class="char-img" src="${esc(ctx.image || ch.image)}" alt="${esc(name)}">` +
      `<div class="char-tag"><span class="char-mood">${moodIcon}</span>${esc(name)}</div></div>`;
  }

  function phoneCall(v, lang) {
    const talking = v.state === "talking";
    const inner = `<div class="call-screen ${talking ? "is-talking" : "is-ringing"}">` +
      `${dangerBadge(v, lang)}<div class="call-state">${esc(M(lang, talking ? "talking" : "incoming"))}</div>` +
      `<div class="call-avatar">${talking ? "🎥" : "📞"}<span class="ring r1"></span><span class="ring r2"></span></div>` +
      `<div class="call-name">${esc(L(v.caller, lang))}</div><div class="call-number">${esc(v.number)}</div>` +
      `<div class="call-actions"><span class="call-btn decline">✕<small>${esc(M(lang, "decline"))}</small></span>` +
      `<span class="call-btn accept">✆<small>${esc(M(lang, "accept"))}</small></span></div></div>`;
    return phone(inner, "phone-call");
  }

  function smsThread(v, lang, opts) {
    opts = opts || {};
    return `<div class="app-header"><span class="app-back">‹</span><div class="app-title">` +
      `<div class="app-avatar">${esc((v.from || "?").slice(0, 1))}</div><div><b>${esc(v.from)}</b>` +
      `<small>${esc(M(lang, "messages"))}</small></div></div>${dangerBadge(v, lang)}</div>` +
      `<div class="thread"><div class="thread-day">${esc(M(lang, "today"))}</div>` +
      `<div class="bubble in ${v.danger ? "is-danger" : ""}">${esc(L(v.text, lang))}` +
      `${v.link ? "<br>" + linkHtml(v.link, opts.linkClickable) : ""}<span class="bubble-time">${esc(M(lang, "now"))}</span></div></div>`;
  }

  function sms(v, lang, ctx) {
    if (ctx.locked) {
      return phone(`<div class="lock-screen"><div class="lock-time">9:41</div>` +
        `<button type="button" class="notif" data-tap-open="1"><span class="notif-icon">✉️</span><span>` +
        `<b>${esc(M(lang, "new_sms"))}</b><small>${esc(v.from)} · ${esc(M(lang, "tap_open"))}</small></span></button></div>`, "phone-sms");
    }
    return phone(smsThread(v, lang, { linkClickable: ctx.linkClickable }), "phone-sms");
  }

  function messenger(v, lang, ctx) {
    const msgs = (v.messages || []).map((m) =>
      `<div class="bubble ${m.me ? "out" : "in"} ${v.danger && !m.me ? "is-danger" : ""}">${esc(L(m.text, lang))}</div>`).join("");
    const link = v.link ? `<div class="bubble in ${v.danger ? "is-danger" : ""}">${linkHtml(v.link, ctx.linkClickable)}</div>` : "";
    const inner = `<div class="app-header messenger-header"><span class="app-back">‹</span><div class="app-title">` +
      `<div class="app-avatar emoji">${esc(v.avatar || "👤")}</div><div><b>${esc(L(v.name, lang))}</b>` +
      `<small>${esc(M(lang, "online"))}</small></div></div>${dangerBadge(v, lang)}</div>` +
      `<div class="thread chat-bg">${msgs}${link}</div>` +
      `<div class="chat-input"><span>…</span><span class="send">➤</span></div>`;
    return phone(inner, "phone-messenger");
  }

  function browserChrome(url, danger, lang, body) {
    return `<div class="browser"><div class="browser-bar ${danger ? "is-danger" : ""}">` +
      `<span class="lock">${danger ? "🔓" : "🔒"}</span><span class="url">${esc(url)}</span>` +
      `${danger ? `<span class="not-secure">${esc(M(lang, "not_secure"))}</span>` : ""}</div>` +
      `<div class="browser-body">${body}</div></div>`;
  }

  function website(v, lang) {
    let body;
    if (v.offline) {
      body = `<div class="site-offline"><div class="offline-icon">🦖</div><b>${esc(M(lang, "offline"))}</b>` +
        `<small>${esc(v.url)} — ${esc(M(lang, "offline_sub"))}</small></div>`;
    } else if (v.variant === "listing") {
      body = `<div class="listing"><div class="listing-photo">${esc(v.icon || "📦")}</div>` +
        `<div class="listing-title">${esc(L(v.title, lang))}</div><div class="listing-price">${esc(v.price)}</div>` +
        `<div class="listing-seller">${esc(M(lang, "seller"))}: ${esc(L(v.seller, lang))}</div>` +
        `${v.danger ? dangerBadge(v, lang) : ""}<div class="site-btn">${esc(M(lang, "write"))}</div></div>`;
    } else if (v.variant === "permission") {
      body = `<div class="permission"><div class="perm-icon">📲</div><b>${esc(L(v.title, lang))}</b>` +
        `<div class="perm-actions"><span class="perm-deny">${esc(M(lang, "deny"))}</span>` +
        `<span class="perm-allow">${esc(M(lang, "allow"))}</span></div></div>`;
    } else {
      const fields = (v.fields || []).map((f) =>
        `<label class="site-field"><span>${esc(L(f, lang))}</span><i></i></label>`).join("");
      body = `<div class="site-page"><div class="site-logo">${v.danger ? "⚡" : "🌐"}</div>` +
        `<h4>${esc(L(v.title, lang))}</h4>${fields}${fields ? `<div class="site-btn">${esc(M(lang, "pay"))}</div>` : ""}</div>`;
    }
    return phone(browserChrome(v.url, v.danger, lang, body), "phone-web");
  }

  function bankScreen(v, lang, ctx) {
    if (ctx.locked) {
      return phone(`<div class="lock-screen"><div class="lock-time">9:41</div>` +
        `<button type="button" class="notif" data-tap-open="1"><span class="notif-icon">🏦</span><span>` +
        `<b>${esc(M(lang, "new_notice"))}</b><small>${esc(M(lang, "tap_open"))}</small></span></button></div>`, "phone-bank");
    }
    const minus = String(v.delta || "").trim().startsWith("−") || String(v.delta || "").trim().startsWith("-");
    const inner = `<div class="bank-app ${v.blocked ? "is-blocked" : ""}"><div class="bank-top">${esc(M(lang, "bank"))}</div>` +
      `<div class="bank-card"><small>${esc(M(lang, "balance"))}</small><div class="bank-balance">${esc(v.balance)}</div>` +
      `<div class="bank-card-num">•••• 4821</div>${v.blocked ? `<div class="bank-blocked">🔒 ${esc(M(lang, "blocked"))}</div>` : ""}</div>` +
      `<div class="bank-op-title">${esc(M(lang, "last_op"))}</div>` +
      `<div class="bank-op"><span class="op-icon">${minus ? "↗" : "↙"}</span><span class="op-note">${esc(L(v.note, lang))}</span>` +
      `<span class="op-delta ${minus ? "minus" : "plus"}">${esc(v.delta)}</span></div></div>`;
    return phone(inner, "phone-bank");
  }

  function suspiciousLink(v, lang, ctx) {
    if (v.channel === "messenger") return messenger(v, lang, ctx);
    return phone(smsThread(v, lang, { linkClickable: ctx.linkClickable }), "phone-sms");
  }

  function card(v, lang, kind) {
    const label = { warning: M(lang, "important"), explanation: M(lang, "rule"), conclusion: M(lang, "remember") }[kind];
    return `<div class="info-card card-${kind} ${v.good ? "is-good" : ""}"><div class="info-icon">${esc(v.icon || "ℹ️")}</div>` +
      `<div class="info-label">${esc(label)}</div><div class="info-title">${esc(L(v.title, lang))}</div>` +
      `${kind === "conclusion" ? '<div class="confetti"><i></i><i></i><i></i><i></i><i></i><i></i></div>' : ""}</div>`;
  }

  function choice(v, lang, ctx) {
    const mock = v && v.mockup;
    if (mock && RENDER[mock]) return RENDER[mock](v, lang, ctx);
    return `<div class="info-card card-choice"><div class="info-icon">❓</div></div>`;
  }

  const RENDER = {
    character: character,
    phone_call: phoneCall,
    sms: sms,
    messenger: messenger,
    website: website,
    bank_screen: bankScreen,
    suspicious_link: suspiciousLink,
    warning: (v, lang) => card(v, lang, "warning"),
    explanation: (v, lang) => card(v, lang, "explanation"),
    conclusion: (v, lang) => card(v, lang, "conclusion"),
    choice: choice
  };

  function renderVisual(type, visual, lang, ctx) {
    const fn = RENDER[type];
    return fn ? fn(visual || {}, lang, ctx || {}) : "";
  }

  // ---- quiz mockups with selectable elements (find_suspicious) ---------------------------

  function findMockup(kind, options, lang, selected, reveal) {
    const el = (o) => {
      const sel = selected.has(o.id) ? " is-selected" : "";
      const state = reveal ? (reveal[o.id] || "") : "";
      return `<button type="button" class="hotspot part-${esc(o.part || "text")}${sel} ${state}" data-option="${esc(o.id)}">` +
        `${esc(L(o.text, lang))}</button>`;
    };
    const by = (part) => options.filter((o) => o.part === part).map(el).join("");
    const rest = (parts) => options.filter((o) => parts.indexOf(o.part) === -1).map(el).join("");
    let inner;
    if (kind === "sms") {
      inner = `<div class="app-header"><span class="app-back">‹</span><div class="app-title"><div class="app-avatar">✉</div>` +
        `<div>${by("from")}</div></div></div><div class="thread"><div class="bubble in hot-bubble">${rest(["from"])}</div></div>`;
    } else if (kind === "website") {
      inner = `<div class="browser"><div class="browser-bar is-danger">🔓 ${by("url")}</div>` +
        `<div class="browser-body"><div class="site-page">${by("timer")}${by("title")}${by("field")}` +
        `${rest(["url", "timer", "title", "field"])}</div></div></div>`;
    } else if (kind === "install") {
      inner = `<div class="install"><div class="perm-icon">📲</div><b>${esc(M(lang, "install"))}</b>${rest(["button"])}${by("button")}</div>`;
    } else {
      inner = `<div class="bank-app"><div class="bank-top">${esc(M(lang, "notice"))}</div><div class="hot-list">` +
        `${options.map(el).join("")}</div></div>`;
    }
    return phone(inner, "phone-find");
  }

  window.CSA = { esc, L, M, phone, renderVisual, findMockup };
})();
