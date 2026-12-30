// 확장을 실제 크로미움에 올려, AI 챗봇들이 쓰는 편집기에서 가림이 되는지 시험한다.
// 실행: npm install && node run.mjs   (Playwright와 크로미움은 따로 설치되어 있어야 한다)
// 실제 사이트에 접속하지 않는다. https://chatgpt.com/ 요청을 가로채 시험용 페이지를 돌려준다.
import assert from "node:assert";
import fs from "node:fs";
import http from "node:http";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const esbuild = require("esbuild");

const here = path.dirname(fileURLToPath(import.meta.url));
const extension = path.resolve(here, "../..");
const KINDS = (process.argv[2] || "textarea,plain,prosemirror,quill,lexical").split(",");

const AWS = "AKIA" + "ABCDEFGH".repeat(2);
const PEM = ["-----BEGIN RSA PRIVATE" + " KEY-----", "MIIabc", "-----END RSA PRIVATE" + " KEY-----"];

const bundle = await esbuild.build({
  entryPoints: [path.join(here, "editors.js")],
  bundle: true,
  write: false,
  format: "iife",
  logLevel: "error",
});
const html = `<!doctype html><meta charset="utf-8">
<style>#editor, #editor * { white-space: pre-wrap } #editor, textarea { min-height: 80px; width: 500px; border: 1px solid #888 }</style>
<div id="editor"></div><button id="send">보내기</button><button id="other">다른 버튼</button>
<script>${bundle.outputFiles[0].text.replaceAll("</script", "<\\/script")}</script>`;

const reports = [];
const server = http.createServer((req, res) => {
  let body = "";
  req.on("data", (chunk) => (body += chunk));
  req.on("end", () => {
    reports.push(body);
    res.end();
  });
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const reportUrl = `http://127.0.0.1:${server.address().port}/report`;

const context = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), "garigae-")), {
  channel: "chromium",
  headless: !process.env.HEADED,
  args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`],
});
await context.route("https://chatgpt.com/**", (route) => route.fulfill({ contentType: "text/html", body: html }));
await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: "https://chatgpt.com" });
const worker = context.serviceWorkers()[0] || (await context.waitForEvent("serviceworker"));
const configure = (settings) => worker.evaluate((s) => chrome.storage.local.set(s), settings);
// 브라우저를 켠 직후에는 정책 저장소의 응답이 몇 초 늦다. 그동안 확장은 모든 종류를 가린다.
await worker.evaluate(() => chrome.storage.managed.get());

async function open(kind) {
  const page = await context.newPage();
  await page.goto(`https://chatgpt.com/?editor=${kind}`);
  await page.locator('textarea, [contenteditable="true"]').first().click();
  const state = async () => {
    await page.waitForTimeout(250);
    const s = await page.evaluate(() => ({ text: window.getText(), sent: window.sent.slice() }));
    // 편집기마다 줄 사이에 넣는 빈 줄의 수가 다르다.
    const lines = (text) => text.replace(/\n+/g, "\n").replace(/\u00a0/g, " ").trim();
    return { text: lines(s.text), sent: s.sent.map(lines) };
  };
  return { page, state };
}

const tests = {
  async "민감정보가 없으면 그대로 보낸다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("안녕하세요");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual((await state()).sent, ["안녕하세요"]);
  },

  async "입력한 민감정보는 Enter를 막고 가린다"(kind) {
    reports.length = 0;
    await configure({ account: "kim", reportUrl, expose: [] });
    const { page, state } = await open(kind);
    await page.keyboard.type("번호는 010-1234-5678 입니다");
    await page.keyboard.press("Enter");
    let s = await state();
    assert.deepStrictEqual(s.sent, [], "첫 Enter는 막혀야 한다");
    assert.strictEqual(s.text, "번호는 <PHONE_1> 입니다");
    await page.keyboard.press("Enter");
    s = await state();
    assert.deepStrictEqual(s.sent, ["번호는 <PHONE_1> 입니다"]);

    assert.strictEqual(reports.length, 1, "보고는 한 번");
    assert.ok(!reports[0].includes("1234"), "보고에 값 전체가 없어야 한다");
    const report = JSON.parse(reports[0]);
    assert.strictEqual(report.account, "kim");
    assert.strictEqual(report.site, "chatgpt.com");
    assert.deepStrictEqual(report.findings, [{ category: "PHONE", value: "010-****-5678" }]);
    await configure({ account: "", reportUrl: "" });
  },

  async "보내기 버튼 클릭도 막고 가린다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("메일 kim@example.com 확인");
    await page.click("#send");
    let s = await state();
    assert.deepStrictEqual(s.sent, [], "첫 클릭은 막혀야 한다");
    assert.strictEqual(s.text, "메일 <EMAIL_1> 확인");
    await page.click("#send");
    assert.deepStrictEqual((await state()).sent, ["메일 <EMAIL_1> 확인"]);
  },

  async "여러 줄을 붙여넣으면 가려서 붙여넣는다"(kind) {
    const { page, state } = await open(kind);
    const text = `user=kim@example.com\nphone=010-1234-5678\nkey=${AWS}\n다시 로그인: kim@example.com`;
    const masked = "user=<EMAIL_1>\nphone=<PHONE_1>\nkey=<AWS_KEY_1>\n다시 로그인: <EMAIL_1>";
    await page.evaluate((t) => navigator.clipboard.writeText(t), text);
    await page.keyboard.press("Control+V");
    assert.strictEqual((await state()).text, masked);
    await page.keyboard.press("Enter");
    assert.deepStrictEqual((await state()).sent, [masked]);
  },

  async "여러 줄에 걸친 개인키도 가린다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("키: ");
    for (const line of PEM) {
      await page.keyboard.press("Shift+Enter");
      await page.keyboard.type(line);
    }
    await page.keyboard.press("Enter");
    let s = await state();
    assert.deepStrictEqual(s.sent, []);
    assert.ok(s.text.includes("<PRIVATE_KEY_1>") && !s.text.includes("MIIabc"), s.text);
    await page.keyboard.press("Enter");
    s = await state();
    assert.strictEqual(s.sent.length, 1);
    assert.ok(!s.sent[0].includes("MIIabc"), s.sent[0]);
  },

  async "노출로 설정한 종류는 가리지 않는다"(kind) {
    await configure({ expose: ["EMAIL"] });
    const { page, state } = await open(kind);
    await page.waitForTimeout(200);
    await page.keyboard.type("메일 kim@example.com 번호 010-1234-5678");
    await page.keyboard.press("Enter");
    assert.strictEqual((await state()).text, "메일 kim@example.com 번호 <PHONE_1>");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual((await state()).sent, ["메일 kim@example.com 번호 <PHONE_1>"]);
    await configure({ expose: [] });
  },
};

let failed = 0;
for (const kind of KINDS) {
  for (const [name, run] of Object.entries(tests)) {
    try {
      await run(kind);
      console.log(`ok    ${kind}: ${name}`);
    } catch (e) {
      failed += 1;
      console.log(`FAIL  ${kind}: ${name}\n      ${String(e.message).split("\n").slice(0, 6).join("\n      ")}`);
    }
    for (const page of context.pages()) await page.close();
  }
}
await context.close();
server.close();
console.log(failed ? `\n실패 ${failed}건` : "\n모두 통과");
process.exit(failed ? 1 : 0);
