// 첨부 파일에서 글자를 꺼낸다. 모두 브라우저 안에서 하고, 밖으로 보내지 않는다.
// 읽을 수 있는 것: 텍스트 파일(txt, csv, 코드 등), 엑셀(xlsx), 워드(docx), 파워포인트(pptx), 한글(hwpx).
// PDF, 그림, 구버전 파일(xls, doc, hwp), 암호를 건 파일은 읽지 못하고 null을 돌려준다.
(function (root) {
  "use strict";
  const MAX_FILE = 20 * 1024 * 1024;
  const MAX_TEXT = 5 * 1000 * 1000; // 이보다 길면 검사하는 동안 화면이 멈춘다.
  const MAX_UNZIPPED = 100 * 1024 * 1024; // 작은 압축 파일이 거대하게 풀리는 것을 막는다.

  // ── 텍스트 파일 ────────────────────────────────────────────────

  function decode(bytes) {
    const [a, b] = bytes;
    if (a === 0xff && b === 0xfe) return new TextDecoder("utf-16le").decode(bytes);
    if (a === 0xfe && b === 0xff) return new TextDecoder("utf-16be").decode(bytes);
    if (bytes.includes(0)) return null; // 텍스트 파일이 아니다.
    // 글자로 되어 있지만 내용은 다르게 적혀 있는 파일(PDF, RTF, 메일). 그대로 검사하면 깨끗하다고 잘못 알게 된다.
    const head = new TextDecoder("latin1").decode(bytes.subarray(0, 4096));
    if (/^\s*(?:%PDF|%!PS|\{\\rtf)/.test(head) || /^(?:content-transfer-encoding|mime-version):/im.test(head)) return null;
    // 한국의 엑셀은 CSV를 CP949로 저장하기도 한다. 브라우저의 euc-kr이 CP949다.
    for (const encoding of ["utf-8", "euc-kr"]) {
      try {
        return new TextDecoder(encoding, { fatal: true }).decode(bytes);
      } catch (e) {
        // 다음 것을 해 본다.
      }
    }
    return null;
  }

  // ── 압축 풀기 ────────────────────────────────────────────────

  // 압축 파일의 목차를 읽는다. 이름 → { method, size, at }
  function entries(bytes) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    let end = bytes.length - 22;
    while (end >= 0 && end > bytes.length - 65558 && view.getUint32(end, true) !== 0x06054b50) end -= 1;
    if (end < 0 || view.getUint32(end, true) !== 0x06054b50) throw new Error("zip이 아니다");
    const count = view.getUint16(end + 10, true);
    let at = view.getUint32(end + 16, true);
    const files = new Map();
    for (let i = 0; i < count; i += 1) {
      if (view.getUint32(at, true) !== 0x02014b50) throw new Error("목차가 올바르지 않다");
      const [nameLength, extra, comment] = [28, 30, 32].map((o) => view.getUint16(at + o, true));
      const name = new TextDecoder().decode(bytes.subarray(at + 46, at + 46 + nameLength));
      if (view.getUint16(at + 8, true) & 1) throw new Error("암호가 걸려 있다");
      files.set(name, {
        method: view.getUint16(at + 10, true),
        size: view.getUint32(at + 20, true),
        at: view.getUint32(at + 42, true),
      });
      at += 46 + nameLength + extra + comment;
    }
    return files;
  }

  function opener(bytes) {
    const files = entries(bytes);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    let total = 0;
    async function open(name) {
      const { method, size, at } = files.get(name);
      const start = at + 30 + view.getUint16(at + 26, true) + view.getUint16(at + 28, true);
      const data = bytes.subarray(start, start + size);
      if (method !== 0 && method !== 8) throw new Error("모르는 압축 방식");
      const stream = new Blob([data]).stream();
      const reader = (method === 8 ? stream.pipeThrough(new DecompressionStream("deflate-raw")) : stream).getReader();
      const parts = [];
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        total += value.length;
        if (total > MAX_UNZIPPED) {
          reader.cancel().catch(() => {});
          throw new Error("너무 크다");
        }
        parts.push(value);
      }
      const xml = new DOMParser().parseFromString(await new Blob(parts).text(), "application/xml");
      if (xml.getElementsByTagName("parsererror").length) throw new Error("XML이 올바르지 않다");
      return xml;
    }
    return { names: [...files.keys()], open };
  }

  // sheet2가 sheet10보다 먼저 오게 한다.
  const byNumber = (a, b) => a.localeCompare(b, "en", { numeric: true });
  const all = (node, name) => [...node.getElementsByTagNameNS("*", name)];
  const flat = (text) => text.replace(/\s+/g, " ").trim();

  // ── 문서 ────────────────────────────────────────────────────

  // 문단 하나의 글자. 안에 든 표와 글상자의 문단은 따로 읽으므로 뺀다. 지운 흔적(delText)도 파일에는 남아 있다.
  function textOf(paragraph) {
    let text = "";
    const walk = (node, inText) => {
      for (const child of node.childNodes) {
        if (child.nodeType === 3 || child.nodeType === 4) text += inText ? child.data : "";
        else if (child.nodeType !== 1 || child.localName === "p" || child.localName === "tr" || child.localName === "tabs") continue;
        else if (child.localName === "tab") text += "\t";
        else if (child.localName === "br" || child.localName === "lineBreak") text += "\n";
        else walk(child, inText || child.localName === "t" || child.localName === "delText");
      }
    };
    walk(paragraph, false);
    return text;
  }

  function up(node, name) {
    let parent = node.parentElement;
    while (parent && parent.localName !== name) parent = parent.parentElement;
    return parent;
  }

  // 문단마다 한 줄로 만든다. 표는 줄마다 칸을 탭으로 나눠, 제목이 성명인 칸도 찾을 수 있게 한다.
  function paragraphs(xml) {
    const cell = (tc) => flat(all(tc, "p").filter((p) => up(p, "tc") === tc).map(textOf).join(" "));
    const lines = [];
    for (const node of xml.getElementsByTagNameNS("*", "*")) {
      if (node.localName === "tr") lines.push([...node.children].filter((n) => n.localName === "tc").map(cell).join("\t"));
      else if (node.localName === "p" && !up(node, "tr")) lines.push(textOf(node));
    }
    return lines.join("\n");
  }

  async function sheets({ names, open }) {
    const strings = names.includes("xl/sharedStrings.xml")
      ? all(await open("xl/sharedStrings.xml"), "si").map((si) =>
          flat(all(si, "t").filter((t) => t.parentElement.localName !== "rPh").map((t) => t.textContent).join("")))
      : [];
    const column = (ref) => [...ref.replace(/[^A-Z]/g, "")].reduce((n, ch) => n * 26 + ch.charCodeAt(0) - 64, 0) - 1;
    const texts = [];
    for (const name of names.filter((n) => /^xl\/worksheets\/[^/]+\.xml$/.test(n)).sort(byNumber)) {
      const lines = [];
      let width = 0;
      for (const row of all(await open(name), "row")) {
        const cells = [];
        for (const c of all(row, "c")) {
          const type = c.getAttribute("t");
          const v = all(c, "v")[0];
          let value = type === "inlineStr" ? flat(all(c, "t").map((t) => t.textContent).join("")) : v ? v.textContent : "";
          if (type === "s") value = strings[Number(value)] || "";
          // 숫자로 저장된 휴대폰 번호는 앞의 0이 사라져 있다.
          else if ((!type || type === "n") && /^1[016789][0-9]{7,8}$/.test(value)) value = "0" + value;
          const at = c.getAttribute("r") ? column(c.getAttribute("r")) : cells.length;
          if (at >= 0 && at < 16384) cells[at] = flat(value);
        }
        width = Math.max(width, cells.length);
        lines.push(cells);
      }
      // 줄마다 칸의 수가 같아야 표로 알아본다.
      texts.push(lines.map((cells) => Array.from({ length: width }, (_, i) => cells[i] || "").join("\t")).join("\n"));
    }
    // 메모와 글상자
    for (const name of names.filter((n) => /^xl\/(?:comments[^/]*|comments\/[^/]+|threadedComments\/[^/]+|drawings\/[^/]+)\.xml$/.test(n))) {
      const xml = await open(name);
      texts.push(all(xml, "comment").map((c) => all(c, "t").map((t) => t.textContent).join("")).join("\n"),
        all(xml, "threadedComment").map((c) => c.textContent).join("\n"), paragraphs(xml));
    }
    return texts.filter(Boolean).join("\n\n");
  }

  const FORMATS = [
    { is: "xl/workbook.xml", read: sheets },
    { is: "word/document.xml", parts: /^word\/(?:document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$/ },
    { is: "ppt/presentation.xml", parts: /^ppt\/(?:slides|notesSlides|comments)\/[^/]+\.xml$/ },
    { is: "Contents/content.hpf", parts: /^Contents\/(?:section|header)\d*\.xml$/ },
  ];

  async function office(bytes) {
    const zip = opener(bytes);
    const format = FORMATS.find((f) => zip.names.includes(f.is));
    if (!format) return null; // 그냥 압축 파일
    const pictures = zip.names.some((n) => /\/media\/|^BinData\/|\/embeddings\//.test(n));
    if (format.read) return { text: await format.read(zip), table: true, pictures };
    const texts = [];
    for (const name of zip.names.filter((n) => format.parts.test(n)).sort(byNumber)) {
      texts.push(paragraphs(await zip.open(name)));
    }
    return { text: texts.join("\n\n"), table: false, pictures };
  }

  // { text, table, plain, pictures } 또는 null. plain은 원래 텍스트 파일인지, pictures는 문서 안에 검사하지 못한 그림이 있는지.
  async function read(file) {
    if (file.size > MAX_FILE) return null;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const zipped = bytes[0] === 0x50 && bytes[1] === 0x4b && bytes[2] === 3 && bytes[3] === 4;
      const result = zipped ? await office(bytes) : { text: decode(bytes), table: false, plain: true };
      return result && result.text !== null && result.text.length <= MAX_TEXT ? result : null;
    } catch (e) {
      return null;
    }
  }

  // 가린 글로 새 파일을 만든다. 엑셀은 CSV로, 워드 같은 문서는 텍스트 파일로 바뀐다.
  function write(file, { table, plain }, masked) {
    const base = file.name.replace(/\.[^.]*$/, "");
    const quote = (cell) => (/[",]/.test(cell) ? `"${cell.replaceAll('"', '""')}"` : cell);
    const text = table ? masked.split("\n").map((line) => line.split("\t").map(quote).join(",")).join("\r\n") : masked;
    const csv = table || /\.csv$/i.test(file.name);
    // 맨 앞의 표시가 있어야 엑셀이 한글을 깨뜨리지 않는다.
    return new File([csv && !text.startsWith("\ufeff") ? "\ufeff" + text : text],
      plain ? file.name : base + (table ? ".csv" : ".txt"),
      { type: csv ? "text/csv" : plain && file.type ? file.type : "text/plain" });
  }

  root.garigaeInspect = { read, write };
})(globalThis);
