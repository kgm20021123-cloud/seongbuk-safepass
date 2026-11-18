// 세이프패스 챗봇 — 1차: 단순한 둥근 버튼 + 대화창 + /api/chat 호출
// 페이지의 다른 이름과 부딪히지 않게 즉시 실행 함수 안에 둔다. 대화 내용은 이 화면 메모리에만 둔다.
(function () {
  "use strict";
  var LANGS = ["en", "zh", "ja", "ko"];
  var T = {
    en: { open: "Ask the guide", title: "SafePass guide", ph: "Type your question", send: "Send", close: "Close",
      hello: "Hello! Ask me about your stay, daily life in Seongbuk, or travel tips.",
      wait: "Looking it up…", retry: "Please ask again in a moment.", src: "Sources" },
    zh: { open: "向向导提问", title: "SafePass 向导", ph: "请输入您的问题", send: "发送", close: "关闭",
      hello: "您好！可以问我住宿、城北区生活或旅行信息。",
      wait: "正在查找…", retry: "请稍后再问一次。", src: "出处" },
    ja: { open: "ガイドに質問", title: "SafePass ガイド", ph: "質問を入力してください", send: "送信", close: "閉じる",
      hello: "こんにちは！宿泊先、城北区での生活、旅行についてお聞きください。",
      wait: "調べています…", retry: "しばらくしてからもう一度お聞きください。", src: "出典" },
    ko: { open: "안내에게 묻기", title: "세이프패스 안내", ph: "궁금한 것을 적어 주세요", send: "보내기", close: "닫기",
      hello: "안녕하세요! 숙소, 성북 생활, 여행 정보를 물어보세요.",
      wait: "찾아보는 중…", retry: "잠시 뒤 다시 물어봐 주세요.", src: "출처" }
  };
  var ICON_CHAT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.9A8 8 0 1 1 21 12z"/><path d="M8.5 11h.01M12 11h.01M15.5 11h.01"/></svg>';
  var ICON_X = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  var ICON_SEND = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12l16-8-6 16-2.5-6.5L4 12z"/></svg>';

  var history = [];   // 최근 대화 (서버에는 6개까지만 보낸다)
  var busy = false;
  var fab, box, log, form, input, sendBtn, titleEl, closeBtn, lang = "en";

  function context() {
    var c = null;
    try { if (typeof window.SP_CHAT_CONTEXT === "function") c = window.SP_CHAT_CONTEXT(); } catch (e) { c = null; }
    c = c || {};
    return { lang: LANGS.indexOf(c.lang) >= 0 ? c.lang : "en", stay: c.stay && typeof c.stay === "object" ? c.stay : null };
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function scrollDown() { log.scrollTop = log.scrollHeight; }

  function addMe(text) {
    log.appendChild(el("div", "chat-msg chat-me", text));
    scrollDown();
  }

  function addBot(data) {
    var m = el("div", "chat-msg chat-bot");
    if (data.fixed) m.appendChild(el("span", "chat-fixed", data.fixed));   // 고정 문장을 답보다 먼저
    if (data.answer) m.appendChild(el("span", null, data.answer));
    if (data.sources && data.sources.length) m.appendChild(el("span", "chat-src", T[lang].src + ": " + data.sources.join(" · ")));
    log.appendChild(m);
    scrollDown();
    return m;
  }

  function applyLang() {
    var t = T[lang];
    fab.setAttribute("aria-label", t.open);
    fab.title = t.open;
    box.setAttribute("aria-label", t.title);
    titleEl.textContent = t.title;
    closeBtn.setAttribute("aria-label", t.close);
    input.placeholder = t.ph;
    input.setAttribute("aria-label", t.ph);
    sendBtn.setAttribute("aria-label", t.send);
  }

  function open() {
    lang = context().lang;
    applyLang();
    if (!log.childNodes.length) addBot({ answer: T[lang].hello });
    box.hidden = false;
    fab.hidden = true;
    fab.setAttribute("aria-expanded", "true");
    input.focus();
  }

  function close() {
    box.hidden = true;
    fab.hidden = false;
    fab.setAttribute("aria-expanded", "false");
    fab.focus();
  }

  function ask(q) {
    var c = context();
    lang = c.lang;
    busy = true;
    sendBtn.disabled = true;
    addMe(q);
    var wait = el("div", "chat-msg chat-bot chat-wait", T[lang].wait);
    log.appendChild(wait);
    scrollDown();
    var ctrl = typeof AbortController === "function" ? new AbortController() : null;
    var timer = ctrl ? setTimeout(function () { ctrl.abort(); }, 60000) : null;
    fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ q: q, lang: c.lang, stay: c.stay, history: history.slice(-6) }),
      signal: ctrl ? ctrl.signal : undefined
    }).then(function (r) { return r.json(); }).then(function (d) {
      if (!d || !d.ok) throw new Error("fail");
      addBot(d);
      history.push({ role: "user", text: q }, { role: "bot", text: [d.fixed, d.answer].filter(Boolean).join("\n") });
      history = history.slice(-6);
    }).catch(function () {
      addBot({ answer: T[lang].retry });
    }).then(function () {
      if (timer) clearTimeout(timer);
      wait.remove();
      busy = false;
      sendBtn.disabled = false;
      input.focus();
    });
  }

  // SOS 창이 열려 있으면 버튼 · 대화창을 숨긴다
  function watchSOS() {
    var sos = document.getElementById("sos");
    if (!sos) return;
    function sync() {
      var on = !sos.hidden;
      fab.classList.toggle("chat-hide", on);
      box.classList.toggle("chat-hide", on);
    }
    new MutationObserver(sync).observe(sos, { attributes: true, attributeFilter: ["hidden"] });
    sync();
  }

  function build() {
    fab = el("button", "chat-fab");
    fab.type = "button";
    fab.innerHTML = ICON_CHAT;
    fab.setAttribute("aria-haspopup", "dialog");
    fab.setAttribute("aria-expanded", "false");
    fab.setAttribute("aria-controls", "chatBox");

    box = el("div", "chat-box");
    box.id = "chatBox";
    box.hidden = true;
    box.setAttribute("role", "dialog");

    var head = el("div", "chat-head");
    titleEl = el("b");
    closeBtn = el("button", "chat-x");
    closeBtn.type = "button";
    closeBtn.innerHTML = ICON_X;
    head.appendChild(titleEl);
    head.appendChild(closeBtn);

    log = el("div", "chat-log");
    log.setAttribute("aria-live", "polite");

    form = el("form", "chat-form");
    input = el("input", "chat-in");
    input.type = "text";
    input.maxLength = 500;
    input.autocomplete = "off";
    sendBtn = el("button", "chat-send");
    sendBtn.type = "submit";
    sendBtn.innerHTML = ICON_SEND;
    form.appendChild(input);
    form.appendChild(sendBtn);

    box.appendChild(head);
    box.appendChild(log);
    box.appendChild(form);
    document.body.appendChild(fab);
    document.body.appendChild(box);

    fab.addEventListener("click", open);
    closeBtn.addEventListener("click", close);
    box.addEventListener("keydown", function (e) { if (e.key === "Escape") { e.preventDefault(); close(); } });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var q = input.value.trim();
      if (!q || busy) return;
      input.value = "";
      ask(q);
    });

    lang = context().lang;
    applyLang();
    watchSOS();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
  else build();
})();
