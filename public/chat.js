// 세이프패스 챗봇 — 1차: 단순한 둥근 버튼 + 대화창 + /api/chat 호출
// 페이지의 다른 이름과 부딪히지 않게 즉시 실행 함수 안에 둔다. 대화 내용은 이 화면 메모리에만 둔다.
(function () {
  "use strict";
  var LANGS = ["en", "zh", "ja", "ko", "vi"];
  var T = {
    en: { note: "AI answers only from official documents and shows the sources. In an emergency, call 119 or 112 right away.", open: "Ask the guide", title: "SafePass guide", ph: "Type your question", send: "Send", close: "Close",
      hello: "Hello! Ask me about your stay, daily life in Seongbuk, or travel tips.",
      wait: "Looking it up…", retry: "Please ask again in a moment.", src: "Sources", exT: "Try asking",
      exStay: ["What time is check-out?", "What's the Wi-Fi password?", "When do I put out the trash?"],
      exNone: ["What's the weather today?", "How do I separate my trash?", "Who do I call if I'm sick or in danger?"] },
    zh: { note: "AI 只根据官方资料回答，并附上出处。紧急情况请直接拨打 119 或 112。", open: "向向导提问", title: "SafePass 向导", ph: "请输入您的问题", send: "发送", close: "关闭",
      hello: "您好！可以问我住宿、城北区生活或旅行信息。",
      wait: "正在查找…", retry: "请稍后再问一次。", src: "出处", exT: "可以这样问",
      exStay: ["几点退房？", "Wi-Fi密码是什么？", "什么时候扔垃圾？"],
      exNone: ["今天天气怎么样？", "垃圾要怎么分类扔？", "生病或遇到危险时打哪里的电话？"] },
    ja: { note: "AI が公式資料だけをもとに答え、出典を示します。緊急時はすぐ 119 か 112 に電話してください。", open: "ガイドに質問", title: "SafePass ガイド", ph: "質問を入力してください", send: "送信", close: "閉じる",
      hello: "こんにちは！宿泊先、城北区での生活、旅行についてお聞きください。",
      wait: "調べています…", retry: "しばらくしてからもう一度お聞きください。", src: "出典", exT: "たとえば",
      exStay: ["チェックアウトは何時ですか？", "Wi-Fiのパスワードは？", "ごみはいつ出せばいいですか？"],
      exNone: ["今日の天気は？", "ごみはどうやって分別しますか？", "具合が悪いときや危ないときはどこに電話しますか？"] },
    ko: { note: "AI가 공식 문서만 근거로 답하고 출처를 붙여요. 급할 때는 바로 119 · 112에 전화하세요.", open: "안내에게 묻기", title: "세이프패스 안내", ph: "궁금한 것을 적어 주세요", send: "보내기", close: "닫기",
      hello: "안녕하세요! 숙소, 성북 생활, 여행 정보를 물어보세요.",
      wait: "찾아보는 중…", retry: "잠시 뒤 다시 물어봐 주세요.", src: "출처", exT: "이렇게 물어보세요",
      exStay: ["체크아웃은 몇 시예요?", "와이파이 비밀번호가 뭐예요?", "쓰레기는 언제 내놓아요?"],
      exNone: ["오늘 날씨 어때요?", "쓰레기는 어떻게 분리해서 버려요?", "아프거나 위험할 때 어디로 전화해요?"] },
    vi: { note: "AI chỉ trả lời dựa trên tài liệu chính thức và ghi nguồn. Khi khẩn cấp, hãy gọi ngay 119 hoặc 112.", open: "Hỏi hướng dẫn viên", title: "Hướng dẫn SafePass", ph: "Nhập câu hỏi của bạn", send: "Gửi", close: "Đóng",
      hello: "Xin chào! Hãy hỏi tôi về chỗ ở, đời sống ở Seongbuk hoặc thông tin du lịch.",
      wait: "Đang tìm…", retry: "Hãy hỏi lại sau giây lát.", src: "Nguồn", exT: "Bạn có thể hỏi",
      exStay: ["Mấy giờ trả phòng?", "Mật khẩu Wi-Fi là gì?", "Khi nào mang rác ra?"],
      exNone: ["Thời tiết hôm nay thế nào?", "Phân loại rác thế nào?", "Khi bị ốm hoặc gặp nguy hiểm thì gọi số nào?"] }
  };
  var ICON_CHAT = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.9A8 8 0 1 1 21 12z"/><path d="M8.5 11h.01M12 11h.01M15.5 11h.01"/></svg>';
  var ICON_X = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  var ICON_SEND = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12l16-8-6 16-2.5-6.5L4 12z"/></svg>';

  // 버튼 왼쪽 현판 이름표의 둘째 줄 (첫 줄은 챗봇 이름 — 페르소나)
  var TAG = { en: "Ask the AI here", zh: "向 AI 提问", ja: "AI に質問できます", ko: "AI에게 물어보세요", vi: "Hỏi trợ lý AI" };

  var history = [];   // 최근 대화 (서버에는 6개까지만 보낸다)
  var busy = false;
  var fab, box, log, form, input, sendBtn, titleEl, noteEl, closeBtn, tag, tagName, tagSub, lang = "en";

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
    // 가까운 곳 목록 카드: 서버는 주제(near)만 주고, 목록은 화면(index.html SP_CHAT_NEAR)이 공공데이터로 그린다
    if (data.near && typeof window.SP_CHAT_NEAR === "function") {
      var nb = el("div", "chat-near");
      m.appendChild(nb);
      Promise.resolve().then(function () { return window.SP_CHAT_NEAR(data.near, nb); }).then(scrollDown, function () { nb.remove(); });
    }
    log.appendChild(m);
    scrollDown();
    return m;
  }

  // 첫 인사 아래 예시 질문 3개 (숙소가 있을 때와 없을 때 다름). 하나를 누르면 그 질문을 보내고 예시는 사라진다
  function addExamples() {
    var t = T[lang], box2 = el("div", "chat-ex");
    box2.setAttribute("role", "group");
    box2.setAttribute("aria-label", t.exT);
    (context().stay ? t.exStay : t.exNone).forEach(function (q) {
      var b = el("button", null, q);
      b.type = "button";
      b.addEventListener("click", function () { if (busy) return; box2.remove(); ask(q); });
      box2.appendChild(b);
    });
    log.appendChild(box2);
  }

  // 이름 · 첫 인사는 docs/페르소나.md 에서 (/api/persona). 못 받으면 위 T 의 문장을 쓴다
  var P = null;
  function loadPersona() {
    fetch("/api/persona").then(function (r) { return r.json(); }).then(function (d) {
      if (d && d.ok && d.name && d.hello) { P = d; applyLang(); }
    }).catch(function () {});
  }
  function pt(k) {
    return P && P[k === "title" ? "name" : "hello"][lang] || T[lang][k];
  }

  function applyLang() {
    var t = { open: T[lang].open, title: pt("title"), close: T[lang].close, ph: T[lang].ph, send: T[lang].send };
    fab.setAttribute("aria-label", t.open);
    fab.title = t.open;
    tagName.textContent = t.title;
    tagSub.textContent = TAG[lang];
    box.setAttribute("aria-label", t.title);
    titleEl.textContent = t.title;
    noteEl.textContent = T[lang].note;
    closeBtn.setAttribute("aria-label", t.close);
    input.placeholder = t.ph;
    input.setAttribute("aria-label", t.ph);
    sendBtn.setAttribute("aria-label", t.send);
  }

  // 창을 처음 열 때 AI 집(서버 함수)을 미리 깨움 (2026-12-12 함수 나누기 — 질문을 쓰는 동안 깨어나 첫 답이 덜 늦게).
  // 빈 질문은 서버가 AI 를 부르지 않고 바로 돌려보냄(비용 없음) · POST 라 CDN 을 거치지 않고 함수까지 감 · 실패해도 화면은 그대로
  var woke = false;
  function wake() {
    if (woke) return;
    woke = true;
    fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(function () {});
  }

  function open() {
    wake();
    lang = context().lang;
    applyLang();
    if (!log.childNodes.length) { addBot({ answer: pt("hello") }); addExamples(); }
    box.hidden = false;
    fab.hidden = true;
    tag.hidden = true;
    foldTag();
    fab.setAttribute("aria-expanded", "true");
    input.focus();
  }

  function close() {
    box.hidden = true;
    fab.hidden = false;
    tag.hidden = false;
    fab.setAttribute("aria-expanded", "false");
    fab.focus();
  }

  window.SP_CHAT_CLOSE = function () { if (box && !box.hidden) close(); };   // 목록 카드의 「더 보기」가 탭 · SOS 를 열 때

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
      tag.classList.toggle("chat-hide", on);
      box.classList.toggle("chat-hide", on);
    }
    new MutationObserver(sync).observe(sos, { attributes: true, attributeFilter: ["hidden"] });
    sync();
  }

  // 휴대전화는 이름표가 목록을 가리지 않게, 처음 스크롤하거나 챗봇을 한 번 열면 접는다(이 탭을 닫기 전까지 기억). PC 는 늘 보인다 — chat.css
  function foldTag() {
    tag.classList.add("chat-fold");
    try { sessionStorage.setItem("sp_chat_tag", "1"); } catch (e) {}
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

    noteEl = el("p", "chat-note");   // AI 역할 한 줄 (외부 검토: AI 가 무엇을 근거로 답하는지 보이게)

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
    box.appendChild(noteEl);
    box.appendChild(log);
    box.appendChild(form);
    tag = el("div", "chat-tag");   // 현판 이름표: 누르면 챗봇이 열린다. 읽기 프로그램에는 버튼 이름으로 충분해서 숨김
    tag.setAttribute("aria-hidden", "true");
    tagName = el("b");
    tagSub = el("small");
    tag.appendChild(tagName);
    tag.appendChild(tagSub);
    try { if (sessionStorage.getItem("sp_chat_tag")) tag.classList.add("chat-fold"); } catch (e) {}
    document.body.appendChild(tag);
    document.body.appendChild(fab);
    document.body.appendChild(box);

    fab.addEventListener("click", open);
    tag.addEventListener("click", open);
    document.addEventListener("scroll", function once() { foldTag(); document.removeEventListener("scroll", once, true); }, { capture: true, passive: true });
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
    // 화면 언어를 바꾸면(<html lang> 이 바뀜) 이름표 · 버튼 이름도 바로 그 언어로
    new MutationObserver(function () { lang = context().lang; applyLang(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
    loadPersona();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
  else build();
})();
