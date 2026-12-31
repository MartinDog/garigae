// 첨부 파일의 내용을 꺼내 가리는 코드를 진짜 브라우저에서 확인한다. 실행: node inspect.mjs
import assert from "node:assert";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");

const here = path.dirname(fileURLToPath(import.meta.url));
const extension = path.resolve(here, "../..");
const browser = await chromium.launch();
const page = await browser.newPage();
for (const name of ["rules.js", "inspect.js"]) await page.addScriptTag({ path: path.join(extension, name) });

const run = (name, bytes) =>
  page.evaluate(async ([name, data]) => {
    const file = new File([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))], name);
    const content = await garigaeInspect.read(file);
    if (!content) return null;
    const masked = garigaeInspect.write(file, content, new garigae.Masker().mask(content.text));
    return { ...content, name: masked.name, masked: await masked.text() }; // text()는 맨 앞의 표시를 뗀다.
  }, [name, Buffer.from(bytes).toString("base64")]);
const fixture = (name) => run(name, fs.readFileSync(path.join(here, "../files", name)));
const TABLE = "성명\t연락처\t주소\n<NAME_1>\t<PHONE_1>\t<ADDRESS_1>";

const tests = {
  async "엑셀은 표로 읽어 CSV로 만든다"() {
    const r = await fixture("members.xlsx");
    assert.strictEqual(r.name, "members.csv");
    assert.ok(r.text.includes("홍길동\t010-1234-5678\t서울시"), r.text);
    assert.ok(r.masked.includes("<NAME_1>,<PHONE_1>,<ADDRESS_1>\r\n<NAME_2>,<PHONE_2>,<ADDRESS_2>"), r.masked);
    assert.ok(r.masked.includes("문의 <PHONE_3>") && r.masked.includes("<EMAIL_1>"), r.masked);
  },
  async "워드는 머리말과 표까지 읽는다"() {
    const r = await fixture("letter.docx");
    assert.strictEqual(r.name, "letter.txt");
    assert.ok(r.masked.includes("전화는 <PHONE_1>입니다"), r.masked);
    assert.ok(r.masked.includes("담당자: <NAME_1>"), r.masked);
    assert.ok(r.masked.includes(TABLE), r.masked);
  },
  async "파워포인트는 발표자 노트까지 읽는다"() {
    const r = await fixture("deck.pptx");
    for (const part of ["담당 <NAME_1> 과장님", "<PHONE_1>", "<EMAIL_1>"]) assert.ok(r.masked.includes(part), r.masked);
  },
  async "한글(hwpx)의 문단과 표를 읽는다"() {
    const r = await fixture("form.hwpx");
    assert.ok(r.masked.includes("번호는 <PHONE_1>") && r.masked.includes(TABLE), r.masked);
    assert.strictEqual(r.masked.match(/<PHONE_1>/g).length, 2, "표의 글자를 두 번 읽지 않는다");
  },
  async "글자 파일은 이름과 모양을 그대로 둔다"() {
    let r = await run("a.py", 'EMAIL = "kim@example.com"\n');
    assert.deepStrictEqual([r.name, r.masked], ["a.py", 'EMAIL = "<EMAIL_1>"\n']);
    // CP949로 저장한 "성명,전화\n홍길동,010-1234-5678"
    r = await run("a.csv", Buffer.from("bcbab8ed2cc0fcc8ad0ac8abb1e6b5bf2c3031302d313233342d35363738", "hex"));
    assert.strictEqual(r.masked, "성명,전화\n<NAME_1>,<PHONE_1>");
    r = await run("a.txt", Buffer.from("\ufeff번호 010-1234-5678", "utf16le"));
    assert.strictEqual(r.masked, "번호 <PHONE_1>");
  },
  async "읽을 수 없는 파일은 깨끗하다고 하지 않는다"() {
    for (const [name, bytes] of [
      ["a.pdf", "%PDF-1.4\nBT (010-1234-5678) Tj ET"],
      ["a.rtf", "{\\rtf1 \\'b0\\'a1}"],
      ["a.eml", "Subject: x\nContent-Transfer-Encoding: base64\n\nMDEw"],
      ["a.png", Buffer.from("89504e470d0a1a0a0000000d", "hex")],
      ["a.zip", fs.readFileSync(path.join(here, "../files/members.xlsx")).subarray(0, 300)],
      ["big.txt", Buffer.alloc(21 * 1024 * 1024, "a")],
    ]) assert.strictEqual(await run(name, bytes), null, name);
  },
};

let failed = 0;
for (const [name, test] of Object.entries(tests)) {
  try {
    await test();
    console.log(`ok   ${name}`);
  } catch (error) {
    failed += 1;
    console.log(`FAIL ${name}\n${error.message}`);
  }
}
await browser.close();
process.exit(failed ? 1 : 0);
