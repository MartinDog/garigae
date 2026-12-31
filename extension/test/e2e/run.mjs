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
const { LABELS } = require("../../rules.js");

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
<input type="file" id="file" multiple><button id="attach">파일</button><div id="zone">여기에 놓기</div>
<script>
  // 사이트가 받은 파일의 이름과 내용. 실제 사이트처럼 화면에 붙이지 않은 입력칸, 놓기, 붙여넣기를 모두 받는다.
  window.got = [];
  const take = (how, files) => [...files].forEach(async (f) => window.got.push(how + ":" + f.name + ":" + (await f.text()).slice(0, 5)));
  document.getElementById("file").addEventListener("change", (e) => {
    take("input", e.target.files);
    e.target.value = ""; // 비우지 않으면 같은 파일을 다시 골라도 이벤트가 나지 않는다.
  });
  document.getElementById("attach").addEventListener("click", () => {
    const input = Object.assign(document.createElement("input"), { type: "file" });
    input.onchange = () => take("detached", input.files);
    input.click();
  });
  document.addEventListener("dragover", (e) => e.preventDefault());
  document.addEventListener("drop", (e) => { e.preventDefault(); window.drops = (window.drops || 0) + 1; take("drop", e.dataTransfer.files); });
  document.addEventListener("paste", (e) => take("paste", e.clipboardData.files));
</script>
<script>${bundle.outputFiles[0].text.replaceAll("</script", "<\\/script")}</script>`;

const reports = [];
// 관리 서버 흉내. /policy/key로 정책을 주고 /report/key로 보고를 받는다. down이면 받지 못한 것처럼 끊는다.
const office = { down: false, policy: { actions: {}, files: "warn", words: [], version: "aaaaaaaaaaaa" }, asked: [], status: 204 };
const server = http.createServer((req, res) => {
  let body = "";
  req.on("data", (chunk) => (body += chunk));
  req.on("end", () => {
    const url = new URL(req.url, "http://x");
    if (url.pathname.endsWith("/key") && office.down) return req.socket.destroy();
    if (url.pathname.endsWith("/key") && office.gone) return res.writeHead(404, { "Access-Control-Allow-Origin": "*" }).end();
    if (url.pathname === "/policy/key") {
      office.asked.push(Object.fromEntries(url.searchParams));
      res.writeHead(200, { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" });
      return res.end(JSON.stringify(office.policy));
    }
    reports.push(body);
    if (url.pathname === "/report/key") res.writeHead(office.status, { "Access-Control-Allow-Origin": "*" });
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

// 확장이 띄운 안내. 사이트의 스크립트는 읽을 수 없는 곳에 있어 브라우저의 디버깅 기능으로 읽는다.
async function toast(page) {
  const cdp = await context.newCDPSession(page);
  const { strings } = await cdp.send("DOMSnapshot.captureSnapshot", { computedStyles: [] });
  await cdp.detach();
  return strings.filter((s) => s.startsWith("garigae:")).join("\n");
}

// 가리고 이어서 보낼 때까지 기다린다.
async function afterSend(page, state) {
  await page.waitForFunction(() => window.sent.length, null, { timeout: 4000 });
  return (await state()).sent;
}

const tests = {
  async "민감정보가 없으면 그대로 보낸다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("안녕하세요");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual((await state()).sent, ["안녕하세요"]);
  },

  async "입력한 민감정보는 Enter를 누르면 가려서 보낸다"(kind) {
    reports.length = 0;
    await configure({ account: "kim", reportUrl, expose: [] });
    const { page, state } = await open(kind);
    await page.keyboard.type("번호는 010-1234-5678 입니다");
    await page.keyboard.press("Enter");
    await page.keyboard.press("Enter"); // 급하게 두 번 눌러도 한 번만 보낸다.
    assert.deepStrictEqual((await afterSend(page, state)).filter(Boolean), ["번호는 <PHONE_1> 입니다"]);

    assert.strictEqual(reports.length, 1, "보고는 한 번");
    assert.ok(!reports[0].includes("1234"), "보고에 값 전체가 없어야 한다");
    const report = JSON.parse(reports[0]);
    assert.strictEqual(report.account, "kim");
    assert.strictEqual(report.site, "chatgpt.com");
    assert.deepStrictEqual(report.findings, [{ category: "PHONE", value: "010-****-5678", result: "masked" }]);
    await configure({ account: "", reportUrl: "" });
  },

  async "보내기 버튼을 눌러도 가려서 보낸다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("메일 kim@example.com 확인");
    await page.click("#send");
    await page.click("#send"); // 급하게 두 번 눌러도 한 번만 보낸다.
    assert.deepStrictEqual(await afterSend(page, state), ["메일 <EMAIL_1> 확인"]);
    await page.waitForTimeout(600);
    assert.deepStrictEqual((await state()).sent.filter(Boolean), ["메일 <EMAIL_1> 확인"]);
    assert.ok((await toast(page)).includes("가려서 보냈습니다"), await toast(page));
  },

  async "다른 버튼을 눌러도 가린 뒤에 그 버튼만 누른다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("메일 kim@example.com 확인");
    await page.click("#other");
    await page.waitForFunction(() => window.otherClicked);
    assert.deepStrictEqual(await state(), { text: "메일 <EMAIL_1> 확인", sent: [] });
    // 보내기 버튼이 아니면 보냈다거나 다시 보내라고 하지 않는다.
    const said = await toast(page);
    assert.ok(said.includes("가렸습니다") && !/보냈|보내/.test(said), said);
  },

  async "사이트가 다시 일으킨 전송을 받지 않으면 가린 글을 남긴다"(kind) {
    const { page, state } = await open(kind);
    // 사람이 누른 것만 받는 사이트를 흉내 낸다.
    await page.evaluate(() => document.addEventListener("keydown", (e) => e.isTrusted || e.stopImmediatePropagation(), true));
    await page.keyboard.type("메일 kim@example.com 확인");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(500);
    assert.deepStrictEqual(await state(), { text: "메일 <EMAIL_1> 확인", sent: [] });
    // 입력창이 비워지지 않았으면 보냈다고 하지 않는다.
    await page.waitForTimeout(1500);
    const said = await toast(page);
    assert.ok(said.includes("보내졌는지 확인") && !said.includes("보냈습니다"), said);
    await page.keyboard.press("Enter");
    assert.deepStrictEqual((await state()).sent, ["메일 <EMAIL_1> 확인"]);
  },

  async "가리는 동안 입력하면 이어서 보내지 않는다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("번호 010-1234-5678");
    await page.keyboard.press("Enter");
    await page.keyboard.type("x"); // 가리는 중에 누른 키
    await page.waitForTimeout(700);
    const s = await state();
    assert.deepStrictEqual(s.sent, [], "이어서 보내지 않아야 한다");
    assert.ok(s.text.includes("<PHONE_1>") && !s.text.includes("1234"), s.text);
    assert.ok((await toast(page)).includes("보내지 않았습니다"), await toast(page));
    await page.keyboard.press("Enter");
    const sent = (await state()).sent;
    assert.ok(sent.length === 1 && sent[0].includes("<PHONE_1>") && !sent[0].includes("1234"), sent.join());
  },

  async "한글 조합 중의 Enter는 가리지도 보내지도 않는다"(kind) {
    const { page, state } = await open(kind);
    // 조합 중의 Enter도 전송으로 받는 사이트(시험용 페이지가 그렇다)에서 가리지 않은 글이 나가면 안 된다.
    const composingEnter = () => page.evaluate(() => {
      const el = document.querySelector('textarea, [contenteditable="true"]');
      el.dispatchEvent(new KeyboardEvent("keydown", {
        key: "Process", code: "Enter", keyCode: 229, which: 229, isComposing: true, bubbles: true, cancelable: true, composed: true,
      }));
    });
    await page.keyboard.type("번호 010-1234-5678");
    await composingEnter();
    await page.waitForTimeout(400);
    assert.deepStrictEqual(await state(), { text: "번호 010-1234-5678", sent: [] });
    await page.keyboard.press("Enter");
    assert.deepStrictEqual(await afterSend(page, state), ["번호 <PHONE_1>"]);
  },

  async "가리지 못하면 보내지 않는다"(kind) {
    if (!["textarea", "plain"].includes(kind)) return; // 바뀐 글을 되돌리는 사이트를 흉내 낼 수 있는 입력창만
    const { page, state } = await open(kind);
    await page.keyboard.type("번호 010-1234-5678");
    await page.evaluate(() => {
      const el = document.querySelector('textarea, [contenteditable="true"]');
      const put = (text) => (el.matches("textarea") ? (el.value = text) : (el.textContent = text));
      el.addEventListener("input", () => put("번호 010-1234-5678"));
    });
    await page.keyboard.press("Enter");
    await page.waitForTimeout(900);
    assert.deepStrictEqual(await state(), { text: "번호 010-1234-5678", sent: [] });
    assert.ok((await toast(page)).includes("가리지 못했습니다"), await toast(page));
    await page.keyboard.press("Enter");
    await page.waitForTimeout(900);
    assert.deepStrictEqual((await state()).sent, [], "다시 눌러도 보내지 않아야 한다");
  },

  async "정책이 바뀌면 바뀐 정책으로 다시 검사한다"(kind) {
    await configure({ actions: { EMAIL: "allow" } });
    const { page, state } = await open(kind);
    await page.waitForTimeout(200);
    await page.keyboard.type("메일 kim@example.com");
    // 물어보기: 가리지 않기를 골라 둔 값도,
    await configure({ actions: { EMAIL: "warn" } });
    await page.waitForTimeout(200);
    await page.keyboard.press("Enter");
    await page.waitForTimeout(150);
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter"); // 가리지 않기
    await page.waitForTimeout(150);
    // 막기로 바뀌면 보내지 않고,
    await configure({ actions: { EMAIL: "block" } });
    await page.waitForTimeout(200);
    await page.locator('textarea, [contenteditable="true"]').first().click();
    await page.keyboard.press("Enter");
    await page.waitForTimeout(400);
    assert.deepStrictEqual(await state(), { text: "메일 kim@example.com", sent: [] });
    // 가리기로 바뀌면 가려서 보낸다.
    await configure({ actions: { EMAIL: "mask" } });
    await page.waitForTimeout(200);
    await page.keyboard.press("Enter");
    assert.deepStrictEqual(await afterSend(page, state), ["메일 <EMAIL_1>"]);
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

  async "줄이 많은 글도 금방 가려서 붙여넣는다"(kind) {
    // 크로미움은 줄이 많은 글을 textarea에 넣을 때 몹시 느려진다. 2,000줄이 3초 안에 들어가야 한다.
    const { page, state } = await open(kind);
    const text = Array.from({ length: 2000 }, (_, i) => (i % 500 === 499 ? `연락처 010-1234-${5000 + i}` : `메모 ${i}`)).join("\n");
    await page.evaluate((t) => navigator.clipboard.writeText(t), text);
    await page.keyboard.press("Control+V");
    await page.waitForFunction(() => window.getText().includes("<PHONE_4>") && window.getText().includes("메모 1998"), null, { timeout: 3000 });
    const lines = (await state()).text.split("\n");
    assert.deepStrictEqual([lines.length, lines[0], lines[499], lines[1999]], [2000, "메모 0", "연락처 <PHONE_1>", "연락처 <PHONE_4>"]);
    await page.keyboard.press("Enter");
    const sent = (await state()).sent;
    assert.ok(sent.length === 1 && sent[0].includes("<PHONE_4>") && !sent[0].includes("010-1234"), sent[0] && sent[0].slice(0, 80));
  },

  async "여러 줄에 걸친 개인키도 가린다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("키: ");
    for (const line of PEM) {
      await page.keyboard.press("Shift+Enter");
      await page.keyboard.type(line);
    }
    await page.keyboard.press("Enter");
    const all = await afterSend(page, state);
    assert.strictEqual(all.length, 1);
    assert.ok(all[0].includes("<PRIVATE_KEY_1>") && !all[0].includes("MIIabc"), all[0]);
  },

  async "노출로 설정한 종류는 가리지 않는다"(kind) {
    await configure({ actions: { EMAIL: "allow" } });
    const { page, state } = await open(kind);
    await page.waitForTimeout(200);
    await page.keyboard.type("메일 kim@example.com 번호 010-1234-5678");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual(await afterSend(page, state), ["메일 kim@example.com 번호 <PHONE_1>"]);
    await configure({ actions: {} });
  },

  async "막기로 정한 종류는 지우기 전까지 보내지 않는다"(kind) {
    reports.length = 0;
    await configure({ actions: { PHONE: "block" }, account: "kim", reportUrl });
    const { page, state } = await open(kind);
    await page.waitForTimeout(200);
    await page.keyboard.type("번호 010-1234-5678");
    for (let i = 0; i < 3; i += 1) {
      await page.keyboard.press("Enter");
      const s = await state();
      assert.deepStrictEqual(s.sent, []);
      assert.strictEqual(s.text, "번호 010-1234-5678", "내용은 고치지 않는다");
    }
    assert.strictEqual(reports.length, 1, "여러 번 눌러도 보고는 한 번");
    assert.strictEqual(JSON.parse(reports[0]).findings[0].result, "blocked");
    for (let i = 0; i < 13; i += 1) await page.keyboard.press("Backspace");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual((await state()).sent, ["번호"]);

    await page.evaluate(() => navigator.clipboard.writeText("붙여넣기 010-1234-5678"));
    await page.keyboard.press("Control+V");
    assert.ok(!(await state()).text.includes("010-1234"), "붙여넣기도 막는다");
    await configure({ actions: {}, account: "", reportUrl: "" });
  },

  async "물어보기로 정한 종류는 고른 대로 한다"(kind) {
    reports.length = 0;
    await configure({ actions: { PHONE: "warn" }, words: ["프로젝트 가온"], account: "kim", reportUrl });
    const { page, state } = await open(kind);
    await page.waitForTimeout(200);
    await page.keyboard.type("프로젝트 가온 010-1234-5678");
    await page.keyboard.press("Enter");
    let s = await state();
    assert.deepStrictEqual(s.sent, []);
    assert.strictEqual(s.text, "<WORD_1> 010-1234-5678", "가릴 것은 바로 가린다");
    await page.keyboard.press("Escape"); // 취소
    assert.strictEqual((await state()).text, "<WORD_1> 010-1234-5678");
    await page.locator('textarea, [contenteditable="true"]').first().click();
    await page.keyboard.press("End");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(150);
    await page.keyboard.press("Enter"); // 첫 단추: 가리기
    s = await state();
    assert.strictEqual(s.text, "<WORD_1> <PHONE_1>");
    assert.deepStrictEqual(s.sent, []);

    await page.locator('textarea, [contenteditable="true"]').first().click();
    await page.keyboard.press("End");
    await page.keyboard.type(" 010-9999-8888");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(150);
    await page.keyboard.press("Tab"); // 둘째 단추: 그대로 두기
    await page.keyboard.press("Enter");
    await page.waitForTimeout(150);
    assert.deepStrictEqual((await state()).sent, [], "고른 것만으로 보내지는 않는다");
    await page.locator('textarea, [contenteditable="true"]').first().click();
    await page.keyboard.press("Enter");
    assert.deepStrictEqual((await state()).sent, ["<WORD_1> <PHONE_1> 010-9999-8888"]);
    const values = reports.flatMap((r) => JSON.parse(r).findings.map((f) => [f.value, f.result]));
    assert.deepStrictEqual(values, [["프******", "masked"], ["010-****-5678", "masked"], ["010-****-8888", "kept"]]);
    await configure({ actions: {}, words: [], account: "", reportUrl: "" });
  },

  async "첨부 파일은 정책대로 묻거나 막는다"(kind) {
    reports.length = 0;
    await configure({ account: "kim", reportUrl });
    const { page, state } = await open(kind);
    const cdp = await context.newCDPSession(page);
    const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "garigae-file-")), "list.csv");
    fs.writeFileSync(file, "kim,hello");
    // 사람이 고른 것과 같은 이벤트가 나도록 브라우저의 파일 창을 통해 고른다.
    await cdp.send("Page.enable");
    await cdp.send("Page.setInterceptFileChooserDialog", { enabled: true });
    const pick = async (selector) => {
      const opened = new Promise((resolve) => cdp.once("Page.fileChooserOpened", resolve));
      await page.click(selector);
      const { backendNodeId } = await opened;
      await cdp.send("DOM.setFileInputFiles", { files: [file], backendNodeId });
    };
    const drop = async () => {
      const box = await page.locator("#zone").boundingBox();
      const at = { x: box.x + 5, y: box.y + 5, data: { items: [], files: [file], dragOperationsMask: 1 } };
      for (const type of ["dragEnter", "dragOver", "drop"]) await cdp.send("Input.dispatchDragEvent", { type, ...at });
    };
    const paste = async (text) => {
      await page.evaluate(async (t) => {
        const canvas = Object.assign(document.createElement("canvas"), { width: 4, height: 4 });
        canvas.getContext("2d").fillRect(0, 0, 4, 4);
        const png = await new Promise((resolve) => canvas.toBlob(resolve));
        const items = { "image/png": png, ...(t ? { "text/plain": new Blob([t], { type: "text/plain" }) } : {}) };
        await navigator.clipboard.write([new ClipboardItem(items)]);
      }, text);
      await page.locator('textarea, [contenteditable="true"]').first().click();
      await page.keyboard.press("Control+V");
    };
    const ways = { input: () => pick("#file"), detached: () => pick("#attach"), drop, paste };
    const got = async () => {
      await page.waitForTimeout(250);
      return page.evaluate(() => window.got.splice(0).map((g) => g.split(":")[0]));
    };
    const asking = () => page.evaluate(() => Boolean(document.getElementById("garigae-ask")));

    for (const [name, add] of Object.entries(ways)) {
      await add();
      assert.deepStrictEqual(await got(), [], `${name}: 묻기 전에 넘기지 않는다`);
      assert.ok(await asking(), `${name}: 묻는다`);
      await page.keyboard.press("Enter"); // 첫 단추: 첨부하지 않기
      assert.deepStrictEqual(await got(), [], `${name}: 첨부하지 않기`);
      assert.ok(!(await asking()));
      await add();
      await page.waitForTimeout(200);
      await page.keyboard.press("Tab");
      await page.keyboard.press("Enter");
      assert.deepStrictEqual(await got(), [name], `${name}: 첨부하기`);
    }
    // 첨부하지 않은 것은 보고하지 않고, 첨부한 것은 파일 수와 검사했는지만 보고한다. 붙여넣은 그림은 검사하지 못한다.
    const sent = () => reports.splice(0).flatMap((r) => JSON.parse(r).findings);
    assert.ok(!reports.join().includes("list"), "파일 이름을 보내지 않는다");
    const first = sent();
    assert.deepStrictEqual(first, ["kept", "kept", "kept", "unread"].map((result) => ({ category: "FILE", value: "파일 1개", result })),
      JSON.stringify(first));
    assert.strictEqual(await page.evaluate(() => window.drops), 2, "취소해도 놓기가 끝난 것을 알린다");

    // 엑셀에서 복사한 셀처럼 글과 그림이 함께 있으면 글만 넣는다.
    await paste("표 010-1234-5678");
    assert.deepStrictEqual(await got(), []);
    assert.ok(!(await asking()));
    assert.ok((await state()).text.includes("표 <PHONE_1>"), (await state()).text);
    await paste("그냥 글");
    assert.deepStrictEqual(await got(), []);
    assert.ok((await state()).text.includes("그냥 글"));

    await configure({ files: "block" });
    await page.waitForTimeout(200);
    for (const [name, add] of Object.entries(ways)) {
      await page.evaluate(() => document.getElementById("garigae-toast")?.remove());
      await add();
      assert.deepStrictEqual(await got(), [], `${name}: 막기`);
      assert.ok(!(await asking()));
      assert.ok(await page.evaluate(() => Boolean(document.getElementById("garigae-toast"))), `${name}: 막았다고 알린다`);
    }
    const blocked = sent().filter((f) => f.category === "FILE"); // 앞에서 붙여넣은 전화번호의 보고도 있다.
    assert.ok(blocked.length >= 1 && blocked.length <= 4 && blocked.every((f) => f.result === "blocked"), JSON.stringify(blocked));
    await ways.input();
    await page.waitForTimeout(200);
    assert.deepStrictEqual(sent(), [], "같은 파일을 또 막아도 보고는 한 번");
    await configure({ files: "allow" });
    await page.waitForTimeout(200);
    for (const [name, add] of Object.entries(ways)) {
      await add();
      assert.deepStrictEqual(await got(), [name], `${name}: 묻지 않음`);
    }
    assert.deepStrictEqual(sent(), [], "묻지 않으면 보고하지 않는다");
  },

  async "첨부 파일의 내용을 검사해 가려서 붙인다"(kind) {
    reports.length = 0;
    await configure({ account: "kim", reportUrl, files: "warn" });
    const { page, state } = await open(kind);
    await page.keyboard.type("010-9999-8888");
    await page.keyboard.press("Enter"); // 이 대화에서 PHONE_1이 된다.
    await afterSend(page, state);
    const cdp = await context.newCDPSession(page);
    await cdp.send("Page.enable");
    await cdp.send("Page.setInterceptFileChooserDialog", { enabled: true });
    const attach = async (...names) => {
      const opened = new Promise((resolve) => cdp.once("Page.fileChooserOpened", resolve));
      await page.click("#file");
      const { backendNodeId } = await opened;
      await cdp.send("DOM.setFileInputFiles", { files: names.map((n) => path.resolve(extension, "test/files", n)), backendNodeId });
      await page.waitForTimeout(400);
    };
    const got = async () => {
      await page.waitForTimeout(250);
      return page.evaluate(() => window.got.splice(0).map((g) => g.split(":").slice(0, 2).join(":")));
    };
    const asking = () => page.evaluate(() => Boolean(document.getElementById("garigae-ask")));
    await page.evaluate(() => {
      document.getElementById("file").addEventListener("change", async (e) => {
        window.full = await e.target.files[0].text();
      }, true);
    });

    await attach("members.xlsx", "make.py");
    assert.deepStrictEqual(await got(), []);
    await page.keyboard.press("Enter"); // 첫 단추: 가려서 첨부하기
    assert.deepStrictEqual((await got()).sort(), ["input:make.py", "input:members.csv"]);
    const full = await page.evaluate(() => window.full);
    assert.ok(full.includes("<NAME_1>,<PHONE_2>,<ADDRESS_1>"), full);
    assert.ok(!full.includes("1234-5678"));

    await attach("letter.docx");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter"); // 첨부하지 않기
    assert.deepStrictEqual(await got(), []);
    // 가리기로 정한 종류가 들어 있으면 그대로 첨부하는 단추가 없다. 마지막 단추는 첨부하지 않기다.
    await attach("letter.docx");
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual(await got(), []);
    // 물어보기로 정한 종류뿐이면 그대로 첨부할 수 있다.
    await configure({ actions: Object.fromEntries(LABELS.map((label) => [label, "warn"])) });
    await page.waitForTimeout(200);
    await attach("letter.docx");
    await page.keyboard.press("Shift+Tab");
    await page.keyboard.press("Enter"); // 그대로 첨부하기
    assert.deepStrictEqual(await got(), ["input:letter.docx"]);
    await configure({ actions: {} });
    await page.waitForTimeout(200);

    // 파일 이름에 든 민감정보도 가린다. 내용을 읽지 못하는 파일도 이름은 가린다.
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), "garigae-files-"));
    const named = path.join(folder, "list_900101-1234568.txt");
    const unread = path.join(folder, "deal_900101-1234568.pdf");
    fs.writeFileSync(named, "내용에는 없음");
    fs.writeFileSync(unread, Buffer.from([0x25, 0x50, 0x44, 0x46, 0, 1, 2]));
    await attach(named, unread);
    assert.deepStrictEqual(await got(), []);
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter"); // 찾은 것만 가려서 첨부하기
    const renamed = (await got()).sort(); // 시험용 페이지는 파일을 읽는 대로 적어서 순서가 바뀔 수 있다.
    assert.ok(/^input:deal_RRN_\d+\.pdf,input:list_RRN_\d+\.txt$/.test(renamed.join()), renamed.join());
    await configure({ actions: { RRN: "block" } });
    await page.waitForTimeout(200);
    await attach(named);
    assert.ok(!(await asking()));
    assert.deepStrictEqual(await got(), []);

    // "검사한 파일만"이면 검사하지 못하는 파일은 묻지 않고 막고, 검사한 파일은 전처럼 묻는다.
    const scan = path.join(folder, "scan.pdf");
    fs.writeFileSync(scan, Buffer.from([0x25, 0x50, 0x44, 0x46, 0, 1, 2]));
    await configure({ files: "strict" });
    await page.waitForTimeout(200);
    await page.evaluate(() => document.getElementById("garigae-toast")?.remove());
    await attach(scan, "letter.docx");
    assert.ok(!(await asking()));
    assert.deepStrictEqual(await got(), []);
    assert.ok((await toast(page)).includes("검사할 수 없는 파일"), await toast(page));
    await attach("letter.docx");
    assert.ok(await asking());
    await page.keyboard.press("Escape");
    assert.deepStrictEqual(await got(), []);

    // 막기로 정한 종류가 들어 있으면 묻지 않고 막는다.
    await configure({ actions: { NAME: "block" } });
    await page.waitForTimeout(200);
    await attach("letter.docx");
    assert.ok(!(await asking()));
    assert.deepStrictEqual(await got(), []);

    const text = reports.join();
    const sent = reports.splice(0).flatMap((r) => JSON.parse(r).findings).filter((f) => f.category !== "PHONE" || f.value !== "010-****-8888");
    // 가려서 첨부한 것, 원본을 첨부한 것, 검사하지 못한 채 첨부한 것, 막은 것을 나눠서 파일 수만 보고한다.
    assert.deepStrictEqual(sent, [
      ["파일 2개", "masked"], // 엑셀과 make.py
      ["파일 1개", "kept"], // 물어보기뿐이라 그대로 첨부
      ["파일 1개", "masked"], ["파일 1개", "unread"], // 이름을 가린 텍스트 파일과, 내용을 읽지 못한 PDF
      ["파일 1개", "blocked"], ["파일 2개", "blocked"], ["파일 1개", "blocked"],
    ].map(([value, result]) => ({ category: "FILE", value, result })), "파일에서 찾은 것은 보고하지 않는다: " + JSON.stringify(sent));
    assert.ok(!/members|letter|홍|list_|deal_|scan|900101/.test(text));
    await configure({ actions: {}, account: "", reportUrl: "" });
  },

  async "서버가 꺼져 있던 동안의 보고는 켜진 뒤에 한 번씩 보낸다"(kind) {
    if (kind !== "textarea") return; // 편집기와 상관없는 일이다.
    const base = reportUrl.replace(/\/report$/, "");
    const stored = (key) => worker.evaluate(async (k) => (await chrome.storage.local.get(k))[k], key);
    const ask = async (page) => {
      // 정책은 5분에 한 번만 받는다. 시험에서는 바로 받게 한다.
      await worker.evaluate(() => { checked = { from: "", at: 0 }; });
      await page.reload();
      await page.locator("textarea").first().click();
      await page.waitForTimeout(500);
    };
    reports.length = 0;
    Object.assign(office, { down: false, asked: [], status: 204, policy: { actions: { PHONE: "warn" }, files: "warn", words: [], version: "aaaaaaaaaaaa" } });
    await configure({ account: "kim", reportUrl: `${base}/report/key` });
    const { page, state } = await open(kind);
    await ask(page);
    // 확장의 버전과 쓰고 있는 정책의 번호를 알려 준다. 새 정책을 받으면 그 번호를 바로 다시 알린다.
    const version = JSON.parse(fs.readFileSync(path.join(extension, "manifest.json"), "utf8")).version;
    assert.deepStrictEqual(office.asked.slice(0, 2), [{ account: "kim", v: version, p: "" }, { account: "kim", v: version, p: "aaaaaaaaaaaa" }],
      JSON.stringify(office.asked));
    assert.strictEqual((await stored("policy")).version, "aaaaaaaaaaaa");

    // 서버가 꺼져도 마지막으로 받은 정책대로 묻고, 보고는 모아 둔다.
    office.down = true;
    await ask(page);
    for (const number of ["010-1111-2222", "010-3333-4444"]) {
      await page.keyboard.type(number);
      await page.keyboard.press("Enter");
      await page.waitForFunction(() => document.getElementById("garigae-ask"), null, { timeout: 3000 }); // 받아 둔 정책은 물어보기다.
      await page.keyboard.press("Enter"); // 가려서 넣기
      await page.waitForTimeout(600);
    }
    assert.strictEqual(reports.length, 0);
    const waiting = await stored("outbox");
    assert.strictEqual(waiting.length, 2, JSON.stringify(waiting));
    assert.ok(!JSON.stringify(waiting).includes("1111-2222"), "모아 둔 보고에도 값 전체는 없다");
    assert.deepStrictEqual(Object.keys(waiting[0]).sort(), ["account", "findings", "id", "site", "time"]);

    // 옵션 화면에서 왜 보고가 가지 않는지 알 수 있다.
    const options = await context.newPage();
    const link = async (press) => {
      await options.goto(`chrome-extension://${new URL(worker.url()).host}/options.html`);
      await options.waitForSelector("#link:not([hidden])");
      if (press) {
        await options.click("#check");
        await options.waitForFunction(() => !document.getElementById("check").disabled && !document.getElementById("link").textContent.includes("확인하는 중"));
      }
      return options.locator("#link").innerText();
    };
    assert.match(await link(), /회사 서버에 연결하지 못했습니다.*보내지 못한 보고가 2건 있습니다/);

    // 서버가 받았다고 답하지 않으면(여기서는 500) 지우지 않고 다시 보낸다. 번호가 같아 서버는 한 번만 센다.
    Object.assign(office, { down: false, status: 500 });
    await ask(page);
    assert.strictEqual((await stored("outbox")).length, 2);
    const tried = JSON.parse(reports[0]).id;
    reports.length = 0;
    office.status = 204;
    await ask(page);
    const got = reports.map((r) => JSON.parse(r));
    assert.deepStrictEqual(got.map((r) => r.findings[0].value), ["010-****-2222", "010-****-4444"]);
    assert.strictEqual(got[0].id, tried, "다시 보낼 때 번호가 같다");
    assert.notStrictEqual(got[0].id, got[1].id);
    assert.strictEqual(await stored("outbox"), undefined);

    assert.match(await link(true), /^회사 서버와 연결되어 있습니다\. \(/); // "연결 확인"은 기다리지 않고 바로 물어본다.
    // 관리자가 이 PC의 연결을 끊으면 서버는 없는 주소라고 답한다.
    office.gone = true;
    assert.match(await link(true), /이 PC의 연결을 받지 않습니다.*다시 설치하세요/);
    office.gone = false;
    assert.match(await link(true), /연결되어 있습니다/);
    await options.close();
    await page.bringToFront();

    // 형식이 틀렸다는 답(400)을 받은 보고는 버린다. 다시 보내도 받지 않기 때문이다.
    office.status = 400;
    await page.keyboard.type("010-5555-6666");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => document.getElementById("garigae-ask"), null, { timeout: 3000 });
    await page.keyboard.press("Enter");
    await page.waitForTimeout(600);
    assert.strictEqual(await stored("outbox"), undefined);

    // 한 번에 200건이 넘으면 서버가 받지 않으므로 나눠서 보낸다.
    Object.assign(office, { status: 204 });
    reports.length = 0;
    await worker.evaluate(() => report({ site: "chatgpt.com", findings: Array(250).fill({ category: "PHONE", value: "010-****-0000", result: "masked" }) }).then(send));
    await page.waitForTimeout(500);
    assert.deepStrictEqual(reports.map((r) => JSON.parse(r).findings.length), [100, 100, 50]);

    // 서버가 값을 남기지 않기로 했으면 일부를 가린 값도 보내지 않는다. 대기열에도 두지 않는다.
    office.policy = { actions: { PHONE: "mask" }, files: "warn", words: [], collect: "basic", version: "cccccccccccc" };
    await ask(page);
    office.down = true;
    reports.length = 0;
    await page.keyboard.type("010-9999-0000");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(600);
    const held = (await stored("outbox")) || [];
    assert.deepStrictEqual(held.map((r) => r.findings), [[{ category: "PHONE", value: "", result: "masked" }]], JSON.stringify(held));
    office.down = false;
    await ask(page);
    assert.deepStrictEqual(reports.map((r) => JSON.parse(r).findings[0]), [{ category: "PHONE", value: "", result: "masked" }]);
    assert.ok(!reports.join().includes("0000"));

    // 정책을 한 번도 받지 못했으면 설치 파일에 들어 있던 정책을 쓴다. 번호도 그것을 알린다.
    office.down = true;
    await configure({ deployed: { account: "lee", reportUrl: `${base}/report/key`, policy: { actions: { PHONE: "block" }, files: "warn", words: [], version: "bbbbbbbbbbbb" } } });
    await worker.evaluate(() => chrome.storage.local.remove(["policy", "account", "reportUrl"]));
    await ask(page);
    await page.keyboard.type("010-7777-8888");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(500);
    assert.ok((await toast(page)).includes("보낼 수 없는 내용"), await toast(page));
    assert.deepStrictEqual((await state()).sent.filter((t) => t.includes("7777")), []);
    office.down = false;
    office.asked = [];
    await ask(page);
    assert.strictEqual(office.asked[0].p, "bbbbbbbbbbbb", JSON.stringify(office.asked));
    assert.strictEqual(office.asked[0].account, "lee");

    await worker.evaluate(() => chrome.storage.local.remove(["policy", "deployed", "outbox"]));
    await configure({ actions: {}, account: "", reportUrl: "" });
    reports.length = 0;
  },

  async "굵은 글씨로 나뉜 값도 가려서 보낸다"(kind) {
    if (!["plain", "prosemirror", "quill"].includes(kind)) return; // 서식을 넣을 수 있는 편집기만
    const { page, state } = await open(kind);
    await page.keyboard.type("번호 010-1234-");
    await page.keyboard.press("Control+b");
    await page.keyboard.type("5678");
    assert.ok(await page.evaluate(() => Boolean(document.querySelector("#editor b, #editor strong, .ql-editor strong"))), "굵은 글씨가 들어가야 한다");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual(await afterSend(page, state), ["번호 <PHONE_1>"]);
  },

  async "개인정보가 많거나 이름과 계좌번호가 같은 줄에 있으면 막고 이유를 알린다"(kind) {
    const base = reportUrl.replace(/\/report$/, "");
    const policy = { actions: {}, files: "warn", words: [], limit: 3, combos: ["account"], version: "dddddddddddd" };
    Object.assign(office, { down: false, status: 204, policy });
    await configure({ account: "kim", reportUrl: `${base}/report/key`, policy: { ...policy, from: `${base}/policy/key` } });
    const { page, state } = await open(kind);
    await page.waitForTimeout(300);
    const clear = async () => {
      await page.keyboard.press("Control+a");
      await page.keyboard.press("Backspace");
    };

    // 2건은 가려서 보낸다. 같은 번호는 한 번만 센다.
    await page.keyboard.type("010-1111-2222, 010-3333-4444, 010-1111-2222");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual(await afterSend(page, state), ["<PHONE_1>, <PHONE_2>, <PHONE_1>"]);

    // 3건이면 가리지 않고 막는다. 이유를 알려 준다.
    reports.length = 0;
    await page.keyboard.type("010-1111-2222, 010-3333-4444, 010-5555-6666");
    for (let i = 0; i < 2; i += 1) {
      await page.keyboard.press("Enter");
      const s = await state();
      assert.strictEqual(s.sent.length, 1);
      assert.strictEqual(s.text, "010-1111-2222, 010-3333-4444, 010-5555-6666", "내용은 고치지 않는다");
    }
    assert.match(await toast(page), /회사 정책에 따라 보낼 수 없는 내용입니다\. \(전화번호 3\)\n· 개인정보가 3건 들어 있습니다\. 한 번에 3건 이상은 보낼 수 없습니다\.\n줄인 뒤에 보내세요/);
    await page.waitForTimeout(300);
    assert.deepStrictEqual(reports.flatMap((r) => JSON.parse(r).findings.map((f) => f.result)), ["blocked", "blocked", "blocked"]);
    // 줄이면 보낸다.
    for (let i = 0; i < 15; i += 1) await page.keyboard.press("Backspace");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => window.sent.length === 2, null, { timeout: 4000 });
    assert.strictEqual((await state()).sent[1], "<PHONE_1>, <PHONE_2>");

    // 붙여넣는 글도 따진다.
    await page.evaluate(() => document.getElementById("garigae-toast")?.remove());
    await page.evaluate(() => navigator.clipboard.writeText("가 010-1111-2222\n나 010-3333-4444\n다 010-5555-6666"));
    await page.keyboard.press("Control+V");
    await page.waitForTimeout(300);
    assert.strictEqual((await state()).text, "");
    assert.match(await toast(page), /개인정보가 3건 들어 있습니다.*\n붙여넣지 않았습니다/);

    // 나눠서 넣어도 보낼 때는 이미 가린 것까지 함께 센다.
    await page.evaluate(() => navigator.clipboard.writeText("010-1111-2222, 010-3333-4444"));
    await page.keyboard.press("Control+V");
    await page.waitForTimeout(400);
    await page.keyboard.type(" 010-5555-6666");
    await page.keyboard.press("Enter");
    const mixed = await state();
    assert.strictEqual(mixed.sent.length, 2);
    assert.strictEqual(mixed.text, "<PHONE_1>, <PHONE_2> 010-5555-6666");
    await clear();

    // 이름과 계좌번호가 같은 줄에 있으면 한 줄이어도 막는다. 다른 줄에 있으면 가려서 보낸다.
    await page.evaluate(() => document.getElementById("garigae-toast")?.remove());
    await page.keyboard.type("예금주 이름: 김철수 국민은행 123456-04-123456");
    await page.keyboard.press("Enter");
    assert.strictEqual((await state()).sent.length, 2);
    assert.match(await toast(page), /· 이름과 계좌번호가 같은 줄에 있습니다\. \(1줄\)/);
    await clear();
    await page.keyboard.type("국민은행 123456-04-123456");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => window.sent.length === 3, null, { timeout: 4000 });
    assert.strictEqual((await state()).sent[2], "국민은행 <ACCOUNT_1>");

    // 파일은 글과 따로 센다. 걸리면 묻지 않고 막는다.
    if (kind === "textarea") {
      const folder = fs.mkdtempSync(path.join(os.tmpdir(), "garigae-limit-"));
      const many = path.join(folder, "many.csv");
      const few = path.join(folder, "few.csv");
      fs.writeFileSync(many, "전화\n010-1111-2222\n010-3333-4444\n010-5555-6666\n");
      fs.writeFileSync(few, "전화\n010-1111-2222\n010-3333-4444\n");
      const cdp = await context.newCDPSession(page);
      await cdp.send("Page.enable");
      await cdp.send("Page.setInterceptFileChooserDialog", { enabled: true });
      const attach = async (file) => {
        const opened = new Promise((resolve) => cdp.once("Page.fileChooserOpened", resolve));
        await page.click("#file");
        const { backendNodeId } = await opened;
        await cdp.send("DOM.setFileInputFiles", { files: [file], backendNodeId });
        await page.waitForTimeout(500);
      };
      const asking = () => page.evaluate(() => Boolean(document.getElementById("garigae-ask")));
      await page.evaluate(() => document.getElementById("garigae-toast")?.remove());
      await attach(many);
      assert.ok(!(await asking()), "묻지 않고 막아야 한다");
      assert.match(await toast(page), /첨부할 수 없는 파일입니다\.\n· many\.csv: 개인정보가 3건 들어 있습니다/);
      assert.deepStrictEqual(await page.evaluate(() => window.got), []);
      await attach(few);
      assert.ok(await asking(), "적으면 전처럼 묻는다");
      await page.keyboard.press("Escape");
      await cdp.send("Page.setInterceptFileChooserDialog", { enabled: false });
      await cdp.detach();
    }

    office.policy = { actions: {}, files: "warn", words: [], version: "aaaaaaaaaaaa" };
    await worker.evaluate(() => chrome.storage.local.remove(["policy", "outbox"]));
    await configure({ actions: {}, account: "", reportUrl: "" });
    reports.length = 0;
  },

  async "금칙어가 다른 종류와 겹쳐도 막는다"(kind) {
    await configure({ words: ["gaon"], actions: { WORD: "block", EMAIL: "warn" } });
    const { page, state } = await open(kind);
    await page.keyboard.type("문의 gaon@corp-mail.co.kr");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(400);
    assert.ok(!(await page.evaluate(() => Boolean(document.getElementById("garigae-ask")))), "묻지 않고 막아야 한다");
    assert.deepStrictEqual(await state(), { text: "문의 gaon@corp-mail.co.kr", sent: [] });
  },

  async "답변의 표시를 원래 값으로 복사한다"(kind) {
    const { page, state } = await open(kind);
    await page.keyboard.type("번호 010-1234-5678");
    await page.keyboard.press("Enter");
    assert.deepStrictEqual(await afterSend(page, state), ["번호 <PHONE_1>"]);
    // 새 대화의 첫 전송 뒤에 주소가 바뀌어도 이어진다.
    await page.evaluate(() => {
      history.pushState({}, "", "/c/6f1e2a3b-1111");
      const p = Object.assign(document.createElement("p"), { id: "answer", textContent: "연락처는 <PHONE_1>, PHONE_1 그리고 <PHONE_9>" });
      document.body.prepend(p);
    });
    await page.waitForTimeout(700);
    const copy = async () => {
      await page.evaluate(() => navigator.clipboard.writeText("그대로"));
      await page.evaluate(() => getSelection().selectAllChildren(document.getElementById("answer")));
      await page.waitForTimeout(350);
      const bar = await page.evaluate(() => Boolean(document.getElementById("garigae-bar")));
      if (bar) {
        const box = await page.locator("#answer").boundingBox();
        const y = box.y - 20 > 0 ? box.y - 20 : box.y + box.height + 20;
        await page.mouse.click(box.x + 20, y);
        await page.waitForTimeout(150);
      }
      return [bar, await page.evaluate(() => navigator.clipboard.readText())];
    };
    assert.deepStrictEqual(await copy(), [true, "연락처는 010-1234-5678, 010-1234-5678 그리고 <PHONE_9>"]);

    // 표시 위에 마우스를 올리면 말풍선이 뜨고, 사이트의 스크립트는 그 값을 읽지 못한다.
    const at = await page.evaluate(() => {
      const r = document.createRange();
      const node = document.getElementById("answer").firstChild;
      r.setStart(node, 5);
      r.setEnd(node, 14);
      const b = r.getBoundingClientRect();
      return { x: b.x + b.width / 2, y: b.y + b.height / 2 };
    });
    await page.mouse.move(at.x, at.y);
    await page.waitForTimeout(200);
    const seen = await page.evaluate(() => {
      const tip = document.getElementById("garigae-tip");
      return [Boolean(tip), Boolean(tip && tip.shadowRoot), document.documentElement.outerHTML.includes("010-1234-5678")];
    });
    assert.deepStrictEqual(seen, [true, false, false]);

    // 다른 대화의 <PHONE_1>은 다른 값일 수 있으므로 되돌리지 않는다.
    await page.evaluate(() => history.pushState({}, "", "/c/ffffffff-2222"));
    await page.waitForTimeout(700);
    assert.deepStrictEqual(await copy(), [false, "그대로"]);
    // 화면에 이미 있는 번호는 새 값에 쓰지 않는다.
    await page.evaluate(() => getSelection().removeAllRanges());
    await page.locator('textarea, [contenteditable="true"]').first().click();
    await page.keyboard.type("010-5555-6666");
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => window.sent.length > 1);
    assert.deepStrictEqual((await state()).sent.slice(1), ["<PHONE_2>"]);
  },
};

// MEASURE=1 node run.mjs textarea,prosemirror: 시험하지 않고, 붙여넣은 글이 입력창에 들어갈 때까지의 시간을 잰다.
// 민감정보가 없는 글과 스무 줄에 한 줄꼴로 있는 글을 견준다. 결과는 docs/measure.md에 적어 둔다.
if (process.env.MEASURE) {
  const lines = fs.readFileSync(path.resolve(here, "../../../tests/ordinary.txt"), "utf8")
    .split("\n").filter((line) => line.trim() && !line.startsWith("#"));
  await configure({ actions: {}, files: "warn", words: [], account: "", reportUrl: "" });
  for (const kind of KINDS) {
    for (const size of [1_000, 10_000, 100_000]) {
      const times = [];
      for (const personal of [false, true]) {
        let text = "";
        for (let i = 0; text.length < size; i += 1) text += (personal && i % 20 === 19 ? "연락처는 010-1234-5678입니다." : lines[i % lines.length]) + "\n";
        text = text.slice(0, size - 2) + "끝.";
        const { page } = await open(kind);
        await page.evaluate((t) => navigator.clipboard.writeText(t), text);
        const started = Date.now();
        await page.keyboard.press("Control+V");
        await page.waitForFunction((mark) => window.getText().includes("끝.") && window.getText().includes(mark),
          personal ? "<PHONE_1>" : "끝.", { timeout: 120000, polling: 5 });
        times.push(Date.now() - started);
        await page.close();
      }
      console.log(`${kind} ${size.toLocaleString().padStart(7)}자  없는 글 ${String(times[0]).padStart(6)}ms  있는 글 ${String(times[1]).padStart(6)}ms`);
    }
  }
  // 입력창에 이미 있는 글을 보낼 때. 가리지 않도록 정해 붙여넣은 뒤, 가리도록 바꾸고 Enter를 누른다.
  for (const kind of KINDS) {
    for (const count of [10, 50, 150]) {
      await configure({ actions: { PHONE: "allow" } });
      const { page } = await open(kind);
      const text = Array.from({ length: count }, (_, i) => `${lines[i % lines.length]} 010-1234-${String(1000 + i)}`).join("\n");
      await page.evaluate((t) => navigator.clipboard.writeText(t), text);
      await page.keyboard.press("Control+V");
      await page.waitForFunction(() => window.getText().includes("010-1234-1000"));
      await configure({ actions: {} });
      await page.waitForTimeout(300);
      const started = Date.now();
      await page.keyboard.press("Enter");
      await page.waitForFunction(() => window.sent.length, null, { timeout: 120000, polling: 5 });
      const sent = await page.evaluate(() => window.sent[0]);
      console.log(`${kind} 보낼 때 ${String(count).padStart(3)}건  ${String(Date.now() - started).padStart(6)}ms  ${/010-1234/.test(sent) ? "가리지 못함" : "모두 가림"}`);
      await page.close();
    }
  }
  await context.close();
  server.close();
  process.exit(0);
}

let failed = 0;
for (const kind of KINDS) {
  for (const [name, run] of Object.entries(tests)) {
    await configure({ actions: {}, files: "warn", words: [], account: "", reportUrl: "" });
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
