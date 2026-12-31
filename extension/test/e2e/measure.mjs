// 확장이 글과 첨부 파일을 검사하는 데 걸리는 시간을 진짜 브라우저에서 잰다. 결과는 docs/measure.md에 적어 둔다.
// 실행: node measure.mjs   (큰 엑셀과 워드 파일을 만들려면 pip install openpyxl python-docx)
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "../../..");
const ordinary = fs.readFileSync(path.join(root, "tests/ordinary.txt"), "utf8")
  .split("\n").filter((line) => line.trim() && !line.startsWith("#"));
const personal = ["연락처는 010-1234-5678입니다.", "메일은 kim@example.com으로 보내 주세요.", "주민등록번호 900101-1234568"];

// scripts/measure.py와 같은 글: 평범한 업무 문장 스무 줄에 한 줄꼴로 개인정보가 있다.
function sample(size) {
  const parts = [];
  for (let i = 0, total = 0; total < size; i += 1) {
    const line = i % 20 === 19 ? personal[i % 3] : ordinary[i % ordinary.length];
    parts.push(line);
    total += line.length + 1;
  }
  return parts.join("\n").slice(0, size);
}

const MAKE = `
import sys, openpyxl, docx
kind, rows, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
if kind == "xlsx":
    book = openpyxl.Workbook()
    book.active.append(["성명", "연락처", "주소", "메모"])
    for i in range(rows):
        book.active.append(["홍길동", "010-%04d-%04d" % (i % 10000, i % 9999), "서울시 강남구 테헤란로 %d" % (i % 500 + 1), "다음 주에 다시 연락하기로 함"])
    book.save(out)
else:
    doc = docx.Document()
    for i in range(rows):
        doc.add_paragraph("%d번째 문단입니다. 담당자 연락처는 010-%04d-5678이고 나머지는 평범한 글입니다." % (i, i % 10000))
    doc.save(out)
`;

const browser = await chromium.launch();
const page = await browser.newPage();
for (const name of ["rules.js", "inspect.js"]) await page.addScriptTag({ path: path.join(root, "extension", name) });
const middle = (times) => times.sort((a, b) => a - b)[Math.floor(times.length / 2)];

console.log("찾아서 가리는 시간 (브라우저)");
for (const size of [1_000, 10_000, 100_000, 1_000_000]) {
  const { times, found } = await page.evaluate((text) => {
    const times = [];
    let masked = "";
    for (let i = 0; i < 5; i += 1) {
      const started = performance.now();
      masked = new garigae.Masker().mask(text);
      times.push(performance.now() - started);
    }
    return { times, found: (masked.match(/<[A-Z_]+_[0-9]+>/g) || []).length };
  }, sample(size));
  console.log(`  ${size.toLocaleString().padStart(9)}자  ${middle(times).toFixed(1).padStart(8)}ms  가린 것 ${found.toLocaleString()}건`);
}

console.log("첨부 파일을 읽고 가려서 새 파일을 만드는 시간 (브라우저)");
const folder = fs.mkdtempSync(path.join(os.tmpdir(), "garigae-measure-"));
for (const [kind, rows] of [["xlsx", 1_000], ["xlsx", 10_000], ["docx", 1_000], ["docx", 10_000]]) {
  const file = path.join(folder, `${rows}.${kind}`);
  try {
    execFileSync("python3", ["-c", MAKE, kind, String(rows), file], { stdio: "pipe" });
  } catch (e) {
    console.log(`  ${kind} ${rows}줄: 파일을 만들지 못함 (openpyxl, python-docx가 필요함)`);
    continue;
  }
  const bytes = fs.readFileSync(file);
  const result = await page.evaluate(async ([name, data]) => {
    const file = new File([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], name);
    const times = [];
    let found = 0;
    for (let i = 0; i < 3; i += 1) {
      const started = performance.now();
      const content = await garigaeInspect.read(file);
      if (!content) return null;
      const masker = new garigae.Masker();
      garigaeInspect.write(file, content, masker.mask(content.text));
      times.push(performance.now() - started);
      found = masker.find(content.text).length;
    }
    return { times, found };
  }, [path.basename(file), bytes.toString("base64")]);
  const label = `${kind} ${rows.toLocaleString()}줄 (${Math.round(bytes.length / 1024).toLocaleString()}KB)`;
  console.log(result ? `  ${label}  ${middle(result.times).toFixed(0).padStart(6)}ms  찾은 것 ${result.found.toLocaleString()}건` : `  ${label}  검사하지 못함`);
}
fs.rmSync(folder, { recursive: true });
await browser.close();
