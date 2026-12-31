// 체험 페이지. 확장과 같은 코드(rules.js, inspect.js)로 이 화면 안에서만 가린다.
(() => {
  "use strict";
  const { Masker, NAMES } = globalThis.garigae;
  const { read, write } = globalThis.garigaeInspect;
  const $ = (id) => document.getElementById(id);
  // 모두 가짜 값이다.
  const SAMPLE = `고객 불만 메일에 보낼 답장을 써 줘.

고객명: 홍길동
연락처: 010-1234-5678
이메일: gildong@example.com
주소: 서울시 강남구 테헤란로 123, 4층
환불 계좌: 국민은행 123456-04-123456

홍길동 고객님이 배송이 늦어 화가 많이 나셨어.

그리고 주문 조회가 안 되는데 설정도 같이 봐 줘.
API 키: ${"sk-" + "proj-" + "a1B2c3D4".repeat(6)}
DB_PASSWORD=Gildong!2024`;

  function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  const counts = (found) => {
    const n = new Map();
    for (const f of found) n.set(f.label, (n.get(f.label) || 0) + 1);
    return [...n].map(([label, count]) => `${NAMES[label]} ${count}개`).join(", ");
  };

  function show() {
    const text = $("input").value;
    const masker = new Masker();
    const found = masker.find(text);
    masker.reserve(text);
    const out = document.createDocumentFragment();
    let pos = 0;
    for (const f of found) {
      out.append(text.slice(pos, f.start), el("mark", masker.nameOf(f)));
      pos = f.end;
    }
    out.append(text.slice(pos));
    $("output").replaceChildren(out);
    $("result").textContent = !text.trim() ? "" : found.length
      ? `${found.length}개를 가렸습니다. ${counts(found)}`
      : "찾은 것이 없습니다. 모든 정보를 찾지는 못하니 보내기 전에 한 번 더 확인하세요.";
  }

  $("input").addEventListener("input", show);
  $("sample").addEventListener("click", () => {
    $("input").value = SAMPLE;
    show();
  });
  $("clear").addEventListener("click", () => {
    $("input").value = "";
    show();
    $("input").focus();
  });

  $("file").addEventListener("change", async () => {
    const [file] = $("file").files;
    $("file-result").replaceChildren();
    if (!file) return;
    $("file-result").textContent = "검사하는 중입니다.";
    const content = await read(file);
    if ($("file").files[0] !== file) return;
    if (!content) {
      $("file-result").textContent = "이 파일은 내용을 읽지 못했습니다. PDF, 그림, 구버전 파일(xls, doc, hwp), 암호를 건 파일, 20MB가 넘는 파일은 검사할 수 없습니다.";
      return;
    }
    const masker = new Masker();
    const found = masker.find(content.text);
    const lines = [found.length ? `${found.length}개를 찾았습니다. ${counts(found)}` : "찾은 것이 없습니다."];
    if (content.pictures) lines.push("문서 안에 든 그림은 검사하지 못했습니다.");
    $("file-result").replaceChildren(...lines.map((line) => el("p", line)));
    if (!found.length) return;
    const masked = write(file, content, masker.mask(content.text));
    const save = el("button", `가린 파일 내려받기 (${masked.name})`);
    save.type = "button";
    save.addEventListener("click", () => {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(masked);
      link.download = masked.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    });
    $("file-result").append(save);
  });

  $("input").value = SAMPLE;
  show();
})();
