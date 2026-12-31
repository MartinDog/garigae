// 실행: node --test extension/test/rules.test.js
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const { LABELS, NAMES, Masker, find, hint, judge, why, decide } = require("../rules.js");

// 가짜 값. GitHub 푸시 보호에 걸리지 않도록 조립해서 만든다.
const PEM = "-----BEGIN RSA PRIVATE" + " KEY-----\nMIIabc\n-----END RSA PRIVATE" + " KEY-----";
const TOKENS = {
  AWS: "AKIA" + "ABCDEFGH".repeat(2),
  SECRET: "abcdEFGH12".repeat(4),
  GITHUB: "ghp_" + "a1B2".repeat(9),
  GITHUB_PAT: "github_pat_" + "a1".repeat(41),
  JWT: "eyJ" + "hbGciOiJ9" + ".eyJ" + "zdWIiOiIx" + "." + "c2lnbmF0dXJl",
  PEM,
  PEM_ESCAPED: PEM.replaceAll("\n", "\\n"),
  PEM_CUT: PEM.slice(0, 40),
  PEM_NAMES: `START = b"${PEM.split("\n")[0]}"\nEND = b"${PEM.split("\n")[2]}"`,
  OPENAI: "sk-" + "proj-" + "a1B2c3D4".repeat(6),
  ANTHROPIC: "sk-" + "ant-api03-" + "a1B2c3D4".repeat(6),
  GOOGLE: "AI" + "za" + "SyA1b2C3d" + "4E5f6G7h8".repeat(2) + "I9j0K1l2",
  SLACK: "xo" + "xb-" + "123456789012-" + "abcdefghijkl",
  HF: "hf" + "_" + "a1B2c3D4".repeat(4),
  PLAIN: "a1B2c3D4".repeat(4),
  HEX: "0a1b2c3d".repeat(4),
  GROQ: "gs" + "k_" + "a1B2c3D4".repeat(6),
  NPM: "np" + "m_" + "a1B2c3D4".repeat(4) + "e5F6",
  SENDGRID: "S" + "G." + "a1B2c3D4".repeat(2) + "e5F6g7" + "." + "a1B2c3D4".repeat(5) + "e5F",
  TELEGRAM: "123456789" + ":A" + "A" + "a1B2c3D4".repeat(4) + "e",
  STRIPE_TEST: "sk" + "_te" + "st_" + "a1B2c3D4".repeat(3),
};
const fill = (text) => text.replace(/\{([A-Z_]+)\}/g, (_, name) => TOKENS[name]);
const cases = JSON.parse(fs.readFileSync(path.join(__dirname, "../../tests/cases.json"), "utf8"));

test("Python 구현과 같은 케이스를 통과한다", () => {
  for (const [input, expected] of cases.mask) {
    assert.strictEqual(new Masker().mask(fill(input)), expected, input);
  }
  for (const input of cases.keep) {
    assert.strictEqual(new Masker().mask(fill(input)), fill(input), input);
  }
});

test("건수와 조합도 Python 구현과 같게 센다", () => {
  for (const [input, count, combos] of cases.judge) {
    const text = fill(input);
    assert.deepStrictEqual(judge(text, new Masker().find(text)), { count, combos }, input);
  }
  const list = "이름: 김철수 010-1234-5678\n이름: 이영희 010-2345-6789";
  const found = new Masker().find(list);
  assert.deepStrictEqual(why(list, found, {}), []);
  assert.deepStrictEqual(why(list, found, { limit: 5, combos: ["account"] }), []);
  assert.deepStrictEqual(why(list, found, { limit: 4, combos: ["contact"] }), [
    "개인정보가 4건 들어 있습니다. 한 번에 4건 이상은 보낼 수 없습니다.",
    "이름과 연락처(전화번호, 이메일)가 같은 줄에 있습니다. (2줄)",
  ]);
});

test("정책 하나로 글이 어떻게 처리되는지 알려 준다", () => {
  const text = "이름: 김철수 010-1234-5678\n메일 kim@example.com, kim@example.com";
  assert.deepStrictEqual(decide("안녕하세요"), { result: "pass", reasons: [], findings: [], count: 0, masked: "안녕하세요" });
  const masked = decide(text);
  assert.strictEqual(masked.result, "mask");
  assert.strictEqual(masked.masked, "이름: <NAME_1> <PHONE_1>\n메일 <EMAIL_1>, <EMAIL_1>");
  assert.deepStrictEqual(masked.findings.map((f) => [f.label, f.action, f.times]), [["NAME", "mask", 1], ["PHONE", "mask", 1], ["EMAIL", "mask", 2]]);
  assert.strictEqual(masked.count, 3);
  assert.ok(!JSON.stringify(masked.findings).includes("1234-5678"), "찾은 값은 일부를 가려서 보여 준다");

  const asked = decide(text, { actions: { EMAIL: "warn", NAME: "allow" } });
  assert.strictEqual(asked.result, "warn");
  assert.strictEqual(asked.masked, "이름: 김철수 <PHONE_1>\n메일 <EMAIL_1>, <EMAIL_1>");
  assert.strictEqual(asked.count, 2);

  const blocked = decide(text, { actions: { PHONE: "block" }, limit: 3, combos: ["contact", "id"] });
  assert.strictEqual(blocked.result, "block");
  assert.strictEqual(blocked.masked, "");
  assert.deepStrictEqual(blocked.reasons, [
    '전화번호: "막기"로 정해져 있습니다.',
    "개인정보가 3건 들어 있습니다. 한 번에 3건 이상은 보낼 수 없습니다.",
    "이름과 연락처(전화번호, 이메일)가 같은 줄에 있습니다. (1줄)",
  ]);
  // 검사하지 않는 종류는 세지도 않는다.
  assert.strictEqual(decide(text, { actions: { NAME: "allow" }, combos: ["contact"] }).result, "mask");
  assert.strictEqual(decide("가온 프로젝트", { words: ["가온"], actions: { WORD: "block" } }).result, "block");
});

test("금칙어도 Python 구현과 같은 케이스를 통과한다", () => {
  for (const [words, input, expected] of cases.words) {
    const once = new Masker([], words).mask(input);
    assert.strictEqual(once, expected, input);
    assert.strictEqual(new Masker([], words).mask(once), once);
  }
  assert.strictEqual(new Masker(["WORD"], ["가온"]).mask("가온"), "가온");
});

test("가린 표시를 원래 값으로 되돌린다", () => {
  const masker = new Masker([], ["가온"]);
  const text = "kim@example.com 010-1234-5678 가온 KIM@example.com";
  assert.strictEqual(masker.mask(text), "<EMAIL_1> <PHONE_1> <WORD_1> <EMAIL_1>");
  // 답변에서 꺾쇠가 사라져도 되돌리고, 이 대화에서 가리지 않은 번호는 그대로 둔다.
  assert.strictEqual(
    masker.restore("안녕 <EMAIL_1>, EMAIL_1과 PHONE_1, <PHONE_2> MY_EMAIL_1 EMAIL_10"),
    "안녕 kim@example.com, kim@example.com과 010-1234-5678, <PHONE_2> MY_EMAIL_1 EMAIL_10"
  );
  assert.strictEqual(new Masker().restore("<EMAIL_1>"), "<EMAIL_1>");
});

test("조건에 맞는 것만 가린다", () => {
  assert.strictEqual(new Masker().mask("a@x.com 010-1234-5678", (f) => f.label === "PHONE"), "a@x.com <PHONE_1>");
});

test("한 번 가린 이름은 단서가 없어도 가린다", () => {
  const masker = new Masker();
  assert.strictEqual(masker.mask("담당자: 홍길동"), "담당자: <NAME_1>");
  assert.strictEqual(masker.mask("홍길동이 보냈나요?"), "<NAME_1>이 보냈나요?");
});

test("다시 가려도 결과가 같다", () => {
  for (const [input] of cases.mask) {
    const once = new Masker().mask(fill(input));
    assert.strictEqual(new Masker().mask(once), once);
    assert.deepStrictEqual(find(once), []);
  }
});

test("제외한 종류는 가리지 않는다", () => {
  assert.strictEqual(new Masker(["EMAIL"]).mask("a@x.com " + TOKENS.AWS), "a@x.com <AWS_KEY_1>");
});

test("보고용 값은 일부만 보인다", () => {
  const samples = {
    PRIVATE_KEY: PEM,
    JWT: TOKENS.JWT,
    GITHUB_TOKEN: TOKENS.GITHUB,
    AWS_KEY: TOKENS.AWS,
    AWS_SECRET: TOKENS.SECRET,
    API_KEY: TOKENS.OPENAI,
    URL_PASSWORD: "p@ssw0rd",
    PASSWORD: "hunter2secret",
    EMAIL: "kim@example.com",
    RRN: "900101-1234567",
    PASSPORT: "M12345678",
    CARD: "4111 1111 1111 1111",
    BRN: "123-45-67891",
    ACCOUNT: "110-123-456789",
    DRIVER: "11-23-123456-78",
    PHONE: "+82 10-1234-5678",
    NAME: "홍길동",
    ADDRESS: "서울시 강남구 테헤란로 123",
    WORD: "프로젝트 가온",
  };
  assert.deepStrictEqual(Object.keys(samples), LABELS);
  assert.deepStrictEqual(Object.keys(NAMES), LABELS);
  for (const [label, value] of Object.entries(samples)) {
    const shown = hint(label, value);
    assert.ok(!shown.includes(value), label);
    assert.ok(shown.length < value.length + 8, label);
  }
  assert.strictEqual(hint("EMAIL", "kim@example.com"), "k***@example.com");
  assert.strictEqual(hint("RRN", "900101-1234567"), "900101-1******");
  assert.strictEqual(hint("CARD", "4111 1111 1111 1111"), "4111-****-****-1111");
  assert.strictEqual(hint("PHONE", "+82 10-1234-5678"), "010-****-5678");
  assert.strictEqual(hint("PHONE", "02-123-4567"), "02-****-4567");
  assert.strictEqual(hint("NAME", "홍길동"), "홍**");
  assert.strictEqual(hint("ADDRESS", "서울시 강남구 테헤란로 123"), "서울 ***");
  assert.strictEqual(hint("BRN", "123-45-67891"), "123-**-*****");
  assert.strictEqual(hint("ACCOUNT", "110-123-456789"), "****6789");
  assert.strictEqual(hint("WORD", "프로젝트 가온"), "프******");
  assert.strictEqual(hint("AWS_KEY", TOKENS.AWS), "AKIA…EFGH");
  assert.strictEqual(hint("API_KEY", "abcd1234"), "(키 8자)");
  assert.strictEqual(hint("PASSWORD", "hunter2secret"), "(비밀번호 13자)");
  assert.strictEqual(hint("PASSPORT", "m12345678"), "M****5678");
  assert.strictEqual(hint("DRIVER", "11-23-123456-78"), "11-23-******-**");
});

test("겹치면 엄하게 다루는 종류를 남긴다", () => {
  const text = "문의 gaon@corp-mail.co.kr";
  const m = new Masker([], ["gaon"]);
  assert.deepStrictEqual(m.find(text).map((f) => f.label), ["EMAIL"]);
  // 금칙어는 막고 이메일은 물어보기로 정했으면, 이메일에 가려 금칙어가 사라지면 안 된다.
  m.rank = (label) => ({ WORD: 0, EMAIL: 2 }[label] ?? 1);
  assert.deepStrictEqual(m.find(text).map((f) => [f.label, f.value]), [["WORD", "gaon"]]);
  // 같은 정도로 다루면 원래 순서대로 고른다.
  m.rank = () => 1;
  assert.deepStrictEqual(m.find(text).map((f) => f.label), ["EMAIL"]);
});

test("서로 다른 값이 많아도 빠르게 처리한다", () => {
  const text = Array.from({ length: 30000 }, (_, i) => `010-${String(Math.floor(i / 10000)).padStart(4, "0")}-${String(i % 10000).padStart(4, "0")}`).join("\n");
  const start = Date.now();
  const masked = new Masker().mask(text);
  assert.ok(Date.now() - start < 10000);
  assert.strictEqual(masked.split("\n").at(-1), "<PHONE_30000>");
});

test("평범한 업무 글은 건드리지 않는다", () => {
  // 잘못 찾는 비율을 재는 글(scripts/measure.py). 여기서 무엇이든 찾으면 규칙이 나빠진 것이다.
  const lines = fs.readFileSync(path.join(__dirname, "../../tests/ordinary.txt"), "utf8")
    .split("\n").filter((line) => line.trim() && !line.startsWith("#"));
  assert.ok(lines.length >= 150);
  assert.deepStrictEqual(lines.filter((line) => new Masker().mask(line) !== line), []);
});

test("큰 입력도 빠르게 처리한다", () => {
  const start = Date.now();
  for (const chunk of ["a", "1", "eyJ", "a.", "a@", "a://", "0 1", "-----BEGIN ", "계좌", "국민 1-", "12-", "사업자", "이름,", "홍길동 ", "이름,주소\n홍길동,서울시 강남구\n", "서울 강남구 ", "가", "가구 ", "담당자: "]) {
    new Masker().mask(chunk.repeat(Math.floor(300000 / chunk.length)));
  }
  assert.ok(Date.now() - start < 20000);
});
