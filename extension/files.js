// 사이트가 첨부 파일을 받기 전에 붙들어 두고, 읽을 수 있는 파일은 내용을 검사해 정책대로 묻거나 막는다.
// 보고 주소가 있으면 첨부하거나 막은 사실과 파일 수만 보고한다. 이름과 내용, 찾은 것은 보내지 않는다.
(() => {
  "use strict";
  const ui = globalThis.garigaeUi;
  const { action, reporting, report, masker, actionOf, summary } = globalThis.garigaeFiles;
  const { read, write } = globalThis.garigaeInspect;
  const EDITOR = 'textarea, [contenteditable]:not([contenteditable="false"])';
  const held = new WeakSet(); // 파일을 비운 입력칸. 뒤따르는 change도 사이트에 보이지 않게 한다.

  function stop(event) {
    event.preventDefault();
    event.stopImmediatePropagation();
  }

  // 막힌 사람은 여러 번 해 본다. 같은 파일은 10분에 한 번만 보고한다.
  const reported = new Map();
  function reportBlocked(files) {
    const id = files.map((file) => `${file.name}/${file.size}`).join("\n");
    if (Date.now() - (reported.get(id) || -Infinity) < 600000) return;
    reported.set(id, Date.now());
    report(files.length, "blocked");
  }

  const short = (list) => list.slice(0, 5).join(", ") + (list.length > 5 ? ` 외 ${list.length - 5}개` : "");
  const refuse = (files, message) => {
    reportBlocked(files);
    ui.toast(`garigae: ${message}`, true);
    return null;
  };

  // 첨부할 파일을 돌려준다. 가려서 첨부하기를 고르면 가린 파일로 바뀐다. 첨부하지 않으면 null.
  async function allowed(files) {
    if (action() === "block") {
      return refuse(files, "회사 정책에 따라 파일을 첨부할 수 없습니다.\n필요한 내용은 글로 옮겨 적으세요. 글은 민감정보를 가려서 보냅니다.");
    }
    const m = masker();
    const checked = [];
    for (const file of files) {
      const content = await read(file);
      checked.push({ file, content, found: content ? m.find(content.text) : [] });
    }
    const dirty = checked.filter((c) => c.found.length);
    const banned = dirty.flatMap((c) => c.found).filter((f) => actionOf(f) === "block");
    if (banned.length) {
      return refuse(files, `회사 정책에 따라 보낼 수 없는 내용이 파일에 들어 있습니다. (${summary(banned)})\n지운 뒤에 첨부하세요.`);
    }
    const unread = checked.filter((c) => !c.content).map((c) => c.file.name);
    const clean = checked.filter((c) => c.content && !c.found.length).map((c) => c.file.name);
    const converted = dirty.some((c) => !c.content.plain);
    const choice = await ui.ask(
      dirty.length ? "파일에 민감정보가 들어 있습니다" : "이 파일을 AI에 보낼까요?",
      [
        ...dirty.slice(0, 5).map((c) => `${c.file.name}: ${summary(c.found)}`),
        ...(dirty.length > 5 ? [`외 ${dirty.length - 5}개 파일에서도 찾았습니다.`] : []),
        ...(clean.length ? [`${short(clean)}: 검사해서 찾은 것이 없습니다. 회사 기밀은 직접 확인하세요.`] : []),
        ...(unread.length ? [`${short(unread)}: 내용을 검사하지 못했습니다. 개인정보나 회사 기밀이 없는지 직접 확인하세요.`] : []),
        ...(checked.some((c) => c.content && c.content.pictures) ? ["문서 안에 든 그림은 검사하지 못했습니다."] : []),
        ...(converted ? ["가려서 첨부하면 텍스트만 남습니다. 엑셀은 CSV, 문서는 TXT 파일이 됩니다."] : []),
        ...(reporting() ? ["첨부하면 그 사실과 파일 수를 회사에 보고합니다. 파일의 이름과 내용은 보고하지 않습니다."] : []),
      ],
      dirty.length
        ? unread.length
          ? [[null, "첨부하지 않기"], ["mask", "찾은 것만 가려서 첨부하기"], ["attach", "그대로 첨부하기"]]
          : [["mask", "가려서 첨부하기"], [null, "첨부하지 않기"], ["attach", "그대로 첨부하기"]]
        : [[null, "첨부하지 않기"], ["attach", "확인했음, 첨부하기"]]
    );
    if (!choice) return null;
    report(files.length, "kept");
    if (choice === "attach") return files;
    ui.toast(`garigae: 파일에서 민감정보 ${dirty.reduce((n, c) => n + c.found.length, 0)}개를 가려서 첨부했습니다.`);
    return checked.map((c) => (c.found.length ? write(c.file, c.content, m.mask(c.content.text)) : c.file));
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
    const chosen = await allowed(files);
    if (chosen) {
      input.files = bundle(chosen).files;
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
    const chosen = await allowed(files);
    // 첨부하지 않을 때도 빈 것을 놓아, 사이트가 띄운 "여기에 놓으세요" 화면이 닫히게 한다.
    target.dispatchEvent(new DragEvent("drop", {
      dataTransfer: bundle(chosen || []), clientX, clientY, screenX, screenY,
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
    const chosen = await allowed(files);
    if (chosen) {
      target.dispatchEvent(new ClipboardEvent("paste", {
        clipboardData: bundle(chosen), bubbles: true, cancelable: true, composed: true,
      }));
    }
  }

  window.addEventListener("input", onInput, true);
  window.addEventListener("change", onChange, true);
  window.addEventListener("drop", onDrop, true);
  window.addEventListener("paste", onPaste, true);
})();
