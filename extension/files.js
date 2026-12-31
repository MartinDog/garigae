// 첨부 파일은 내용을 검사하지 못한다. 그래서 사이트가 파일을 받기 전에 붙들어 두고, 정책대로 묻거나 막는다.
// 파일을 붙였는지는 어디에도 보고하지 않는다.
(() => {
  "use strict";
  const ui = globalThis.garigaeUi;
  const { action } = globalThis.garigaeFiles;
  const EDITOR = 'textarea, [contenteditable]:not([contenteditable="false"])';
  const held = new WeakSet(); // 파일을 비운 입력칸. 뒤따르는 change도 사이트에 보이지 않게 한다.

  function stop(event) {
    event.preventDefault();
    event.stopImmediatePropagation();
  }

  // 붙여도 되면 true
  async function allowed(files) {
    if (action() === "block") {
      ui.toast("garigae: 회사 정책에 따라 파일을 붙일 수 없습니다.\n필요한 내용은 글로 옮겨 적으세요. 글은 민감정보를 가려서 보냅니다.", true);
      return false;
    }
    const names = files.slice(0, 5).map((file) => file.name).join(", ");
    const choice = await ui.ask(
      "이 파일을 AI에 보낼까요?",
      [files.length > 5 ? `${names} 외 ${files.length - 5}개` : names,
        "파일의 내용은 검사하지 못합니다. 개인정보나 회사 기밀이 없는지 직접 확인하세요."],
      [[null, "붙이지 않기"], ["attach", "확인했음, 붙이기"]]
    );
    return choice === "attach";
  }

  function bundle(files) {
    const data = new DataTransfer();
    for (const file of files) data.items.add(file);
    return data;
  }

  // 우리나 사이트의 스크립트가 만든 이벤트(isTrusted가 아님)는 다시 묻지 않는다.
  const watching = (event) => event.isTrusted && action() !== "allow";

  // ── 파일 고르기 ──────────────────────────────────────────────

  const fileInput = (event) => {
    const node = event.composedPath()[0];
    return node instanceof HTMLInputElement && node.type === "file" ? node : null;
  };

  function onChange(event) {
    const input = fileInput(event);
    if (input && event.isTrusted && held.has(input)) stop(event);
  }

  // 파일을 고르면 input, change 순서로 이벤트가 난다. 앞의 것에서 파일을 비운다.
  async function onInput(event) {
    const input = fileInput(event);
    if (!input || !input.files.length || !watching(event)) return;
    const files = [...input.files];
    stop(event);
    held.add(input);
    // change는 섀도 DOM 밖으로 나오지 않는다.
    const root = input.getRootNode();
    if (root !== document) root.addEventListener("change", onChange, true);
    input.value = "";
    setTimeout(() => held.delete(input));
    if (await allowed(files)) {
      input.files = bundle(files).files;
      input.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    } else {
      input.dispatchEvent(new Event("cancel", { bubbles: true }));
    }
  }

  // ── 끌어다 놓기 ──────────────────────────────────────────────

  async function onDrop(event) {
    if (!event.dataTransfer || !event.dataTransfer.files.length || !watching(event)) return;
    const files = [...event.dataTransfer.files];
    const target = event.composedPath()[0];
    const { clientX, clientY, screenX, screenY } = event;
    stop(event);
    const ok = await allowed(files);
    // 붙이지 않을 때도 빈 것을 놓아, 사이트가 띄운 "여기에 놓으세요" 화면이 닫히게 한다.
    target.dispatchEvent(new DragEvent("drop", {
      dataTransfer: bundle(ok ? files : []), clientX, clientY, screenX, screenY,
      bubbles: true, cancelable: true, composed: true,
    }));
  }

  // ── 그림 붙여넣기 ────────────────────────────────────────────

  async function onPaste(event) {
    const data = event.clipboardData;
    if (!data || !data.files.length || !watching(event)) return;
    const target = event.composedPath()[0];
    // 입력창에 글과 그림이 함께 오면 content.js가 글만 붙여넣는다.
    if (data.getData("text/plain") && target instanceof Element && target.closest(EDITOR)) return;
    const files = [...data.files];
    stop(event);
    if (await allowed(files)) {
      target.dispatchEvent(new ClipboardEvent("paste", {
        clipboardData: bundle(files), bubbles: true, cancelable: true, composed: true,
      }));
    }
  }

  window.addEventListener("input", onInput, true);
  window.addEventListener("change", onChange, true);
  window.addEventListener("drop", onDrop, true);
  window.addEventListener("paste", onPaste, true);
})();
