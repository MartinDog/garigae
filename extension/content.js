// AI 챗봇 입력창의 내용을 보내기 전에 가린다.
// 사이트마다 다른 화면 구조에 기대지 않도록 붙여넣기, Enter, 버튼 클릭, 폼 제출을 문서 전체에서 가로챈다.
(() => {
  "use strict";
  const { Masker, find, hint } = globalThis.garigae;

  const EDITOR = 'textarea, [contenteditable]:not([contenteditable="false"])';
  const BUTTON = 'button, [role="button"], input[type="submit"]';
  const MAX_STEPS = 200;

  // 설정을 읽기 전에는 모든 종류를 가린다.
  const masker = new Masker([]);
  let busy = false; // 가리는 중에는 전송을 막는다.
  let ours = false; // 우리가 만든 붙여넣기 이벤트는 다시 검사하지 않는다.

  const refresh = () =>
    globalThis.garigaeSettings.load().then((s) => {
      masker.skip = s.expose;
    });
  refresh();
  chrome.storage.onChanged.addListener(refresh);

  const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

  // ── 입력창 읽기 ──────────────────────────────────────────────

  function textNodes(el) {
    const walker = el.ownerDocument.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    return nodes;
  }

  // 입력창의 글과, 글의 위치를 화면의 위치로 바꾸는 함수를 돌려준다.
  function read(el) {
    if (el.matches("textarea")) return { text: el.value, select: (a, b) => el.setSelectionRange(a, b) };
    const nodes = textNodes(el);
    const starts = [];
    let text = "";
    for (const node of nodes) {
      if (starts.length) text += "\n";
      starts.push(text.length);
      text += node.data;
    }
    const locate = (pos) => {
      let i = starts.length - 1;
      while (i > 0 && starts[i] > pos) i -= 1;
      return [nodes[i], Math.min(pos - starts[i], nodes[i].data.length)];
    };
    const select = (a, b) => {
      const range = el.ownerDocument.createRange();
      range.setStart(...locate(a));
      range.setEnd(...locate(b));
      const selection = el.ownerDocument.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    };
    return { text, select };
  }

  const dirty = (el) => find(read(el).text, masker.skip).length > 0;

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
  const insert = (el, text) => el.ownerDocument.execCommand("insertText", false, text);

  // 입력창의 민감정보를 하나씩 표시로 바꾼다. 끝까지 가렸으면 가린 내역을, 실패하면 null을 돌려준다.
  async function maskEditor(el) {
    const done = [];
    for (let step = 0; step < MAX_STEPS; step += 1) {
      const { text, select } = read(el);
      masker.reserve(text);
      const [f] = find(text, masker.skip);
      if (!f) return done;
      el.focus();
      select(f.start, f.end);
      await tick(); // 편집기가 바뀐 선택 영역을 알아차릴 시간을 준다.
      insert(el, masker.nameOf(f));
      await tick(); // 편집기가 화면을 다시 그릴 시간을 준다.
      if (read(el).text === text) return null; // 바뀌지 않았다.
      done.push(f);
    }
    return null;
  }

  // ── 알림 ────────────────────────────────────────────────────

  let toastTimer;
  function toast(message, warn) {
    let host = document.getElementById("garigae-toast");
    if (!host) {
      host = document.createElement("div");
      host.id = "garigae-toast";
      host.attachShadow({ mode: "open" }).innerHTML =
        '<div role="status" aria-live="assertive" style="position:fixed;z-index:2147483647;' +
        "right:16px;bottom:16px;max-width:360px;padding:12px 14px;border-radius:8px;" +
        "font:14px/1.5 system-ui,sans-serif;color:#fff;box-shadow:0 4px 16px rgba(0,0,0,.3);" +
        'white-space:pre-line"></div>';
      document.documentElement.appendChild(host);
    }
    const box = host.shadowRoot.firstChild;
    box.style.background = warn ? "#b42318" : "#1f2937";
    box.textContent = message;
    host.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (host.hidden = true), warn ? 12000 : 7000);
  }

  function summary(findings) {
    const counts = {};
    for (const f of findings) counts[f.label] = (counts[f.label] || 0) + 1;
    return Object.entries(counts)
      .map(([label, n]) => `${label} ${n}`)
      .join(", ");
  }

  function report(findings) {
    if (!findings.length) return;
    chrome.runtime
      .sendMessage({
        type: "report",
        site: location.hostname,
        findings: findings.map((f) => ({ category: f.label, value: hint(f.label, f.value) })),
      })
      .catch(() => {});
  }

  // ── 가로채기 ────────────────────────────────────────────────

  async function clean(targets, done, verb) {
    busy = true;
    let failed = false;
    try {
      for (const el of targets) {
        const result = await maskEditor(el);
        if (result) done.push(...result);
        else failed = true;
      }
    } catch (e) {
      failed = true;
    } finally {
      busy = false;
    }
    report(done);
    if (failed) {
      toast(
        "garigae: 민감정보를 자동으로 가리지 못했습니다.\n직접 지운 뒤 보내세요. 지우기 전에는 전송을 막습니다.",
        true
      );
    } else if (done.length) {
      toast(`garigae: 민감정보 ${done.length}개(${summary(done)})를 ${verb}`);
    }
  }

  function stop(event) {
    event.preventDefault();
    event.stopImmediatePropagation();
  }

  // 보내려는 순간: 입력창에 민감정보가 남아 있으면 전송을 막고 가린다.
  function onSubmit(event) {
    if (busy) return stop(event);
    const targets = editors(event).filter(dirty);
    if (!targets.length) return;
    stop(event);
    clean(targets, [], "가렸습니다.\n확인한 뒤 다시 보내세요.");
  }

  // 붙여넣는 순간: 가린 글을 대신 붙여넣는다.
  function onPaste(event) {
    if (ours) return;
    const origin = event.composedPath()[0];
    const el = origin instanceof Element ? origin.closest(EDITOR) : null;
    const text = event.clipboardData ? event.clipboardData.getData("text/plain") : "";
    if (!el || !text) return;
    masker.reserve(text);
    const found = find(text, masker.skip);
    if (!found.length) return;
    stop(event);
    const masked = masker.mask(text);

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
    tick().then(() => clean([el], found, "가려서 붙여넣었습니다."));
  }

  window.addEventListener("paste", onPaste, true);
  window.addEventListener("submit", onSubmit, true);
  window.addEventListener(
    "keydown",
    (event) => {
      // 한글 조합 중의 Enter는 전송이 아니다.
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
        onSubmit(event);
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
})();
