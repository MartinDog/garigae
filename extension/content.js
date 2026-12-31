// AI 챗봇 입력창의 내용을 보내기 전에 가린다.
// 사이트마다 다른 화면 구조에 기대지 않도록 붙여넣기, Enter, 버튼 클릭, 폼 제출을 문서 전체에서 가로챈다.
(() => {
  "use strict";
  const { Masker, NAMES, PERSONAL, hint, why } = globalThis.garigae;
  const ui = globalThis.garigaeUi;

  const EDITOR = 'textarea, [contenteditable]:not([contenteditable="false"])';
  const BUTTON = 'button, [role="button"], input[type="submit"]';
  const MAX_STEPS = 200;

  const PASTED = "가려서 붙여넣었습니다.";
  const POLICY_EVERY = 10 * 60 * 1000;

  let actions = {}; // 종류마다 할 일. 설정을 읽기 전에는 모든 종류를 가린다.
  let files = "warn";
  let words = [];
  let limit = 0; // 한 번에 보내는 개인정보가 이 수 이상이면 막는다. 0이면 쓰지 않는다.
  let combos = []; // 이름과 같은 줄에 있으면 막을 조합
  let company = false; // 종류별 처리 방법을 관리자가 정했는지. 막은 이유를 말할 때 쓴다.
  let reporting = false; // 보고 주소가 있는지
  let busy = false; // 가리는 중에는 전송을 막는다.
  let sending = false; // 우리가 전송을 다시 일으킨 직후. 급하게 또 누른 전송을 막아 두 번 보내지 않게 한다.
  let edits = 0; // 사람이 입력창을 고친 횟수. 가리는 사이에 바뀌었으면 이어서 보내지 않는다.
  let composing = false; // 한글처럼 조합해서 입력하는 중인지. 조합 중에는 전송을 다시 일으키지 않는다.
  let ours = false; // 우리가 만든 붙여넣기 이벤트는 다시 검사하지 않는다.
  const approved = new Set(); // 물어봤을 때 "가리지 않기"를 고른 값. 이 탭에서만 기억한다.

  const actionOf = (f) => actions[f.label] || "mask";
  const STRICT = { block: 0, mask: 1, warn: 2 };
  // 겹쳐서 찾은 것은 엄하게 다루는 쪽을 남긴다.
  const rank = (label) => STRICT[actions[label] || "mask"] ?? 1;
  const idOf = (f) => `${f.label}\u0000${f.key}`;
  // 막은 이유를 함께 보여 준다. reasons는 건수 정책과 조합 정책에 걸린 이유.
  const BLOCKED = (findings, reasons = []) => {
    const kinds = [...new Set(findings.filter((f) => actionOf(f) === "block").map((f) => NAMES[f.label]))];
    return [
      `${company || reasons.length ? "회사 정책" : "설정"}에 따라 보낼 수 없는 내용입니다.${findings.length ? ` (${summary(findings)})` : ""}`,
      ...(kinds.length ? [`· ${kinds.join(", ")}: "막기"로 정해져 있습니다.`] : []),
      ...reasons.map((reason) => `· ${reason}`),
    ].join("\n");
  };

  const refresh = () =>
    globalThis.garigaeSettings.load().then((s) => {
      actions = s.actions;
      files = s.files;
      words = s.words;
      limit = s.limit;
      combos = s.combos;
      company = s.managed.includes("actions");
      reporting = Boolean(s.reportUrl);
    });
  refresh();
  chrome.storage.onChanged.addListener(refresh);

  // 관리 서버의 정책이 바뀌었는지 가끔 확인하게 한다.
  const askPolicy = () => {
    try {
      chrome.runtime.sendMessage({ type: "policy" }).catch(() => {});
    } catch (e) {
      // 확장을 새로 고치면 이 스크립트는 연결이 끊긴다.
    }
  };
  if (window === window.top) {
    askPolicy();
    setInterval(askPolicy, POLICY_EVERY);
  }

  // ── 대화마다 따로 번호 매기기 ───────────────────────────────

  // 다른 대화의 <PHONE_1>은 다른 값일 수 있다. 섞이면 엉뚱한 원래 값을 보여 주게 되므로 주소마다 나눈다.
  const maskers = new Map();
  let path = location.pathname;
  let sentAt = -Infinity;
  // 대화의 주소에는 /c/6f1e2a3b-... 처럼 긴 번호가 들어 있다.
  const isTalk = (p) => /\/(?=[^/]*[0-9])[A-Za-z0-9_-]{8,}(?:\/|$)/.test(p);

  function masker() {
    if (location.pathname !== path) {
      const before = path;
      path = location.pathname;
      // 새 대화에서 첫 글을 보내면 주소가 대화의 주소로 바뀐다. 같은 대화이므로 이어서 쓴다.
      const started = !isTalk(before) && isTalk(path) && Date.now() - sentAt < 15000;
      if (started && maskers.has(before) && !maskers.has(path)) {
        maskers.set(path, maskers.get(before));
        maskers.delete(before);
      }
      sentAt = -Infinity;
    }
    if (!maskers.has(path)) maskers.set(path, new Masker());
    const current = maskers.get(path);
    current.skip = Object.keys(actions).filter((label) => actions[label] === "allow");
    current.words = words;
    current.rank = rank;
    return current;
  }
  setInterval(masker, 500); // 주소가 바뀐 때를 놓치지 않는다.

  // 예전에 가린 대화를 다시 열었을 때, 화면에 이미 있는 번호를 다른 값에 붙이지 않게 한다.
  const reservePage = () => document.body && masker().reserve(document.body.textContent);

  // 처리해야 할 것. 사용자가 가리지 않기로 한 값은 뺀다.
  const pending = (text) =>
    masker().find(text).filter((f) => !(actionOf(f) === "warn" && approved.has(idOf(f))));

  // 건수 정책과 조합 정책에 걸린 이유. 가리기 전의 글로 판단하고, 이미 가린 표시도 함께 센다.
  const ruled = (text) => (limit || combos.length ? why(text, masker().find(text), { limit, combos }) : []);
  const personal = (text) => masker().find(text).filter((f) => PERSONAL.includes(f.label));

  const tick = (ms = 0) => new Promise((resolve) => setTimeout(resolve, ms));

  // ── 입력창 읽기 ──────────────────────────────────────────────

  // 입력창의 글 조각과, 조각마다 앞 조각과 다른 줄에 있는지를 돌려준다.
  // 굵은 글씨나 링크 같은 서식은 한 줄의 값을 여러 조각으로 나눈다. 그런 조각은 이어 붙여야 값을 찾을 수 있다.
  function pieces(el) {
    const view = el.ownerDocument.defaultView;
    const kinds = new Map();
    const inline = (node) => {
      if (!kinds.has(node)) kinds.set(node, /^(inline|contents)$/.test(view.getComputedStyle(node).display));
      return kinds.get(node);
    };
    const lineOf = (node) => {
      let parent = node.parentNode;
      while (parent !== el && parent instanceof view.Element && inline(parent)) parent = parent.parentNode;
      return parent;
    };
    const walker = el.ownerDocument.createTreeWalker(el, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    const nodes = [];
    const breaks = [];
    let broken = false;
    let line = null;
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (node.nodeType !== Node.TEXT_NODE) {
        if (node.nodeName === "BR" || !inline(node)) broken = true;
        continue;
      }
      const here = lineOf(node);
      breaks.push(nodes.length > 0 && (broken || here !== line));
      nodes.push(node);
      line = here;
      broken = false;
    }
    return { nodes, breaks };
  }

  // 입력창의 글과, 글의 위치를 화면의 위치로 바꾸는 함수를 돌려준다.
  function read(el) {
    if (el.matches("textarea")) return { text: el.value, select: (a, b) => el.setSelectionRange(a, b) };
    const { nodes, breaks } = pieces(el);
    const starts = [];
    let text = "";
    nodes.forEach((node, i) => {
      if (breaks[i]) text += "\n";
      starts.push(text.length);
      text += node.data;
    });
    // 조각의 경계에서 끝나는 값은 뒤 조각의 맨 앞이 아니라 앞 조각의 맨 끝에서 끝낸다.
    const locate = (pos, end) => {
      let i = starts.length - 1;
      while (i > 0 && (starts[i] > pos || (end && starts[i] === pos))) i -= 1;
      return [nodes[i], Math.min(pos - starts[i], nodes[i].data.length)];
    };
    const select = (a, b) => {
      const range = el.ownerDocument.createRange();
      range.setStart(...locate(a));
      range.setEnd(...locate(b, true));
      const selection = el.ownerDocument.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    };
    return { text, select };
  }

  function editors(event) {
    const set = new Set(document.querySelectorAll(EDITOR));
    // 섀도 DOM 안의 입력창은 querySelectorAll로 찾지 못하므로 이벤트가 난 곳도 본다.
    const origin = event && event.composedPath()[0];
    const near = origin instanceof Element ? origin.closest(EDITOR) : null;
    if (near) set.add(near);
    return [...set];
  }

  // ── 입력창 고치기 ────────────────────────────────────────────

  // 사람이 입력한 것처럼 넣어야 사이트의 편집기가 바뀐 내용을 자기 상태에 반영한다.
  const insert = (el, text) => {
    // 크로미움은 줄이 많은 글을 이 방법으로 넣으면 줄 수의 제곱만큼 느려진다(2,500줄에 2~4초).
    // 줄이 많으면 한 번에 넣는다. 사이트의 편집기가 붙여넣기를 직접 처리하지 않을 때만 여기로 온다.
    const lines = text.split("\n");
    if (lines.length > MANY_LINES) {
      if (el.matches("textarea")) {
        // 값을 바로 바꾸고 사이트에 알린다. 이렇게 넣은 글은 실행 취소(Ctrl+Z)로 되돌릴 수 없다.
        el.setRangeText(text, el.selectionStart, el.selectionEnd, "end");
        el.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertFromPaste", data: text }));
        return;
      }
      const escape = (line) =>
        line.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/^ | (?= )/g, "&nbsp;");
      if (el.ownerDocument.execCommand("insertHTML", false, lines.map(escape).join("<br>"))) return;
    }
    el.ownerDocument.execCommand("insertText", false, text);
  };
  const MANY_LINES = 300;

  const focused = (el) => el.getRootNode().activeElement === el;

  // 입력창의 민감정보를 하나씩 표시로 바꾼다. 끝까지 가렸으면 가린 내역을, 실패하면 null을 돌려준다.
  async function maskEditor(el, wants) {
    const done = [];
    let retried = false;
    let stolen = 0;
    const m = masker();
    reservePage();
    for (let step = 0; step < MAX_STEPS; step += 1) {
      const { text, select } = read(el);
      m.reserve(text);
      const f = pending(text).find(wants);
      if (!f) return done;
      if (!focused(el)) {
        el.focus();
        await tick(50); // 초점을 되찾은 편집기는 자기 선택 영역을 되살린 뒤에야 입력을 받는다.
      }
      select(f.start, f.end);
      await tick(); // 편집기가 바뀐 선택 영역을 알아차릴 시간을 준다.
      if (!focused(el)) {
        // 그사이에 다른 곳을 눌러 초점이 옮겨 갔다. 이대로 넣으면 엉뚱한 자리에 들어가므로 초점부터 되찾는다.
        stolen += 1;
        if (stolen > 5) return null;
        continue;
      }
      insert(el, m.nameOf(f));
      await tick(); // 편집기가 화면을 다시 그릴 시간을 준다.
      if (read(el).text === text) {
        if (retried) return null; // 두 번 해도 바뀌지 않았다.
        retried = true;
        await tick(100);
        continue;
      }
      retried = false;
      done.push(f);
    }
    return null;
  }

  // ── 보고 ────────────────────────────────────────────────────

  function summary(findings) {
    const counts = {};
    for (const f of findings) counts[f.label] = (counts[f.label] || 0) + 1;
    return Object.entries(counts)
      .map(([label, n]) => `${NAMES[label]} ${n}`)
      .join(", ");
  }

  // result: masked(가림), kept(직원이 가리지 않기를 고름), blocked(막음)
  function report(findings, result) {
    if (!findings.length) return;
    send(findings.map((f) => ({ category: f.label, value: hint(f.label, f.value), result })));
  }
  const send = (findings) =>
    chrome.runtime.sendMessage({ type: "report", site: location.hostname, findings }).catch(() => {});

  // 막힌 사람은 여러 번 눌러 본다. 같은 값은 10분에 한 번만 보고한다.
  const reported = new Map();
  function reportBlocked(findings) {
    const now = Date.now();
    const fresh = findings.filter((f) => now - (reported.get(idOf(f)) || -Infinity) > 600000);
    for (const f of fresh) reported.set(idOf(f), now);
    report(fresh, "blocked");
  }

  // ── 가로채기 ────────────────────────────────────────────────

  // 입력창의 민감정보를 정책대로 처리한다. done은 붙여넣으면서 이미 가린 것.
  // 막을 것이 있으면 막고, 물어볼 것이 있으면 물어본다. 어느 쪽이든 전송은 사용자가 다시 한다.
  // 가리기만 했으면 resend로 이어서 보낸다.
  async function handle(targets, done, verb, resend) {
    let failed = false;
    async function maskAll(wants) {
      busy = true;
      try {
        for (const el of targets) {
          const result = await maskEditor(el, wants);
          if (result) done.push(...result);
          else failed = true;
        }
      } catch (e) {
        failed = true;
      } finally {
        busy = false;
      }
    }
    const left = (action) => targets.flatMap((el) => pending(read(el).text)).filter((f) => actionOf(f) === action);

    // 붙여넣은 글은 붙여넣을 때 이미 따졌다. 입력창 전체는 보낼 때 따진다.
    const reasons = verb === PASTED ? [] : [...new Set(targets.flatMap((el) => ruled(read(el).text)))];
    // 건수나 조합에 걸렸으면 가리지 않고 막는다. 명단을 하나씩 가리느라 기다리게 하지 않는다.
    if (!reasons.length) await maskAll((f) => actionOf(f) === "mask");
    const banned = left("block");
    const blocked = reasons.length
      ? [...targets.flatMap((el) => personal(read(el).text)), ...banned.filter((f) => !PERSONAL.includes(f.label))] : banned;
    const warned = blocked.length || reasons.length || verb === PASTED ? [] : left("warn");
    if (blocked.length || reasons.length) {
      reportBlocked(blocked);
    } else if (warned.length && !failed) {
      const choice = await ui.ask(
        "민감정보가 들어 있습니다",
        [`${summary(warned)}: ${[...new Set(warned.map((f) => hint(f.label, f.value)))].slice(0, 5).join(", ")}`,
          `${company ? "회사 정책" : "설정"}에서 "물어보기"로 정한 종류입니다.`,
          "가리고 보내는 것을 권합니다. 고른 뒤에 다시 보내세요."],
        [["mask", "가리기"], ["keep", "가리지 않기"], [null, "취소"]]
      );
      if (choice === "mask") {
        await maskAll((f) => actionOf(f) === "warn");
      } else if (choice === "keep") {
        for (const f of warned) approved.add(idOf(f));
        report(warned, "kept");
      }
    }
    report(done, "masked");

    const resolved = done.length && !failed && !blocked.length && !reasons.length && !warned.length;
    const outcome = resend && resolved ? await resend() : null;
    if (outcome) verb = OUTCOME[outcome];
    const masked = done.length ? `민감정보 ${done.length}개(${summary(done)})를 ${verb}` : "";
    if (failed) {
      ui.toast(
        "garigae: 민감정보를 자동으로 가리지 못했습니다.\n직접 지운 뒤 보내세요. 지우기 전에는 전송을 막습니다.",
        true
      );
    } else if (blocked.length || reasons.length) {
      ui.toast(`garigae: ${BLOCKED(blocked, reasons)}\n${reasons.length ? "줄인" : "지운"} 뒤에 보내세요.`, true);
    } else if (masked) {
      ui.toast(`garigae: ${masked}`);
    }
  }

  function stop(event) {
    event.preventDefault();
    event.stopImmediatePropagation();
  }

  // 이름표나 글에 보내기라는 말이 있거나 폼의 제출 버튼이면 보내기 버튼으로 본다.
  const SEND = /send|submit|보내|전송|제출/i;
  function sends(button) {
    if (button.type === "submit" && button.form) return true;
    const text = (button.textContent || "").trim();
    return [button.getAttribute("aria-label"), button.title, button.getAttribute("data-testid"), button.id, button.value,
      text.length <= 20 ? text : ""].some((value) => typeof value === "string" && SEND.test(value));
  }

  // 가린 뒤의 안내. 입력창이 비워진 것만 확인할 수 있으므로, 확인하지 못했으면 보냈다고 말하지 않는다.
  const OUTCOME = {
    sent: "가려서 보냈습니다.",
    unsure: "가렸습니다.\n보내졌는지 확인하고, 보내지지 않았으면 다시 보내세요.",
    clicked: "가렸습니다.",
    changed: "가렸습니다.\n가리는 동안 입력이 있어 보내지 않았습니다. 확인한 뒤 다시 보내세요.",
  };

  // 멈춘 전송을 가린 뒤에 다시 일으키는 함수를 만든다. 그 함수는 OUTCOME의 이름이나, 다시 일으키지 않았으면 null을 돌려준다.
  // 이 사이에 화면이나 입력이 바뀌었거나 가릴 것이 남았으면 보내지 않는다.
  function resender(event, targets) {
    const origin = event.composedPath()[0];
    const button = origin instanceof Element ? origin.closest(BUTTON) : null;
    const { type, submitter, key, code, keyCode, which, ctrlKey, metaKey, altKey } = event;
    const at = location.href;
    const edited = edits;
    // 보내기 버튼이 아닌 버튼은 눌러 주기만 하고, 보냈는지는 말하지 않는다.
    const sender = type !== "click" || sends(button);
    return async () => {
      const texts = targets.map((el) => read(el).text);
      busy = true;
      await tick(100); // 사이트가 바뀐 글을 자기 상태에 반영할 시간을 준다.
      busy = false;
      if (location.href !== at || !(button || origin).isConnected || targets.some((el) => !el.isConnected)) return null;
      if (edits !== edited || composing || targets.some((el, i) => read(el).text !== texts[i])) return "changed";
      if ([...new Set([...targets, ...editors()])].some((el) => pending(read(el).text).length || ruled(read(el).text).length)) return null;
      if (type === "submit") origin.requestSubmit(submitter);
      else if (button) button.click();
      else {
        origin.dispatchEvent(new KeyboardEvent("keydown", {
          key, code, keyCode, which, ctrlKey, metaKey, altKey, bubbles: true, cancelable: true, composed: true,
        }));
      }
      if (!sender) return "clicked";
      sending = true;
      try {
        for (let i = 0; i < 30; i += 1) {
          await tick(50);
          if (i === 8) sending = false; // 사이트가 전송을 받지 않았을 수 있다. 사람이 다시 누르는 것은 막지 않는다.
          if (targets.every((el) => !el.isConnected || !read(el).text.trim())) return "sent";
        }
      } finally {
        sending = false;
      }
      return "unsure";
    };
  }

  // 보내려는 순간: 입력창에 민감정보가 남아 있으면 전송을 멈추고 정책대로 처리한다.
  function onSubmit(event) {
    if (ui.owns(event)) return;
    if (busy || sending) return stop(event);
    const all = editors(event);
    const targets = all.filter((el) => pending(read(el).text).length > 0 || ruled(read(el).text).length > 0);
    if (!targets.length) {
      if (all.some((el) => read(el).text.trim())) sentAt = Date.now();
      return;
    }
    stop(event);
    handle(targets, [], "가렸습니다.\n확인한 뒤 다시 보내세요.", resender(event, targets));
  }

  // 붙여넣는 순간: 막을 것이 있으면 붙여넣지 않고, 가릴 것이 있으면 가린 글을 대신 붙여넣는다.
  // 물어볼 것은 그대로 두었다가 보낼 때 묻는다.
  function onPaste(event) {
    if (ours) return;
    if (busy && event.isTrusted) return stop(event); // 가리는 중에는 붙여넣지 않는다.
    const origin = event.composedPath()[0];
    const el = origin instanceof Element ? origin.closest(EDITOR) : null;
    const text = event.clipboardData ? event.clipboardData.getData("text/plain") : "";
    if (!el || !text) return;
    const found = masker().find(text);
    const reasons = ruled(text);
    const blocked = found.filter((f) => actionOf(f) === "block" || (reasons.length && PERSONAL.includes(f.label)));
    if (blocked.length || reasons.length) {
      stop(event);
      reportBlocked(blocked);
      return ui.toast(`garigae: ${BLOCKED(blocked, reasons)}\n붙여넣지 않았습니다.`, true);
    }
    const wants = (f) => actionOf(f) === "mask";
    const done = found.filter(wants);
    // 엑셀의 셀을 복사하면 글과 함께 그림이 들어 있다. 검사하지 못하는 그림은 빼고 글만 붙여넣는다.
    const picture = files !== "allow" && event.clipboardData.files.length > 0;
    if (!done.length && !picture) return;
    stop(event);
    reservePage();
    const masked = masker().mask(text, wants);

    let handled = false;
    if (!el.matches("textarea")) {
      // 편집기의 붙여넣기 처리에 맡겨야 줄바꿈과 문단이 유지된다.
      const data = new DataTransfer();
      data.setData("text/plain", masked);
      ours = true;
      try {
        handled = !origin.dispatchEvent(
          new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true, composed: true })
        );
      } finally {
        ours = false;
      }
    }
    if (!handled) insert(el, masked);
    // 편집기가 다르게 처리했을 때를 대비해 한 번 더 확인한다.
    tick().then(() => handle([el], done, PASTED));
  }

  window.addEventListener("compositionstart", () => (composing = true), true);
  window.addEventListener("compositionend", () => (composing = false), true);
  for (const type of ["paste", "cut", "drop", "compositionstart"]) {
    window.addEventListener(type, (event) => event.isTrusted && (edits += 1), true);
  }
  window.addEventListener("paste", onPaste, true);
  window.addEventListener("submit", onSubmit, true);
  const MODIFIERS = ["Shift", "Control", "Alt", "Meta", "CapsLock"];

  window.addEventListener(
    "keydown",
    (event) => {
      const during = event.isComposing || event.keyCode === 229;
      const enter = (event.key === "Enter" || (during && /Enter$/.test(event.code))) && !event.shiftKey;
      if (enter && !during) return onSubmit(event);
      if (event.isTrusted && !enter && !MODIFIERS.includes(event.key)) {
        edits += 1;
        // 가리는 중에 누른 키는 입력창에 넣지 않는다. 고치고 있는 자리에 글자가 섞이지 않게 한다.
        if (busy && !during && !ui.owns(event)) return stop(event);
      }
      // 한글 조합 중의 Enter는 글자를 확정할 뿐 전송이 아니다. 대부분의 사이트는 무시하지만, 그대로 보내는 사이트에서
      // 가리지 않은 글이 나가지 않게 한다. 조합 중에는 입력창을 고칠 수 없으므로 사이트가 이 Enter를 보지 못하게만 한다.
      if (enter && !ui.owns(event)
        && (busy || sending || editors(event).some((el) => pending(read(el).text).length || ruled(read(el).text).length))) {
        stop(event);
      }
    },
    true
  );
  window.addEventListener(
    "click",
    (event) => {
      const origin = event.composedPath()[0];
      if (origin instanceof Element && origin.closest(BUTTON)) onSubmit(event);
    },
    true
  );

  globalThis.garigaeFiles = {
    action: () => files,
    reporting: () => reporting,
    masker,
    actionOf,
    summary,
    ruled,
    company: () => company,
    // 처리 결과마다 파일의 수만 보고한다. masked(가려서 첨부), kept(원본 첨부), unread(검사하지 못한 파일 첨부), blocked(막음)
    report: (counts) =>
      send(Object.entries(counts).filter(([, n]) => n).map(([result, n]) => ({ category: "FILE", value: `파일 ${n}개`, result }))),
  };
  globalThis.garigaeRestore.start(masker, () => busy);
})();
