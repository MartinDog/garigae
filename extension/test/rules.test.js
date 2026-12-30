// 실행: node --test extension/test/rules.test.js
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const { LABELS, Masker, find, hint } = require("../rules.js");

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
    URL_PASSWORD: "p@ssw0rd",
    EMAIL: "kim@example.com",
    RRN: "900101-1234567",
    CARD: "4111 1111 1111 1111",
    PHONE: "+82 10-1234-5678",
  };
  assert.deepStrictEqual(Object.keys(samples), LABELS);
  for (const [label, value] of Object.entries(samples)) {
    const shown = hint(label, value);
    assert.ok(!shown.includes(value), label);
    assert.ok(shown.length < value.length + 8, label);
  }
  assert.strictEqual(hint("EMAIL", "kim@example.com"), "k***@example.com");
  assert.strictEqual(hint("RRN", "900101-1234567"), "900101-1******");
  assert.strictEqual(hint("CARD", "4111 1111 1111 1111"), "4111-****-****-1111");
  assert.strictEqual(hint("PHONE", "+82 10-1234-5678"), "010-****-5678");
  assert.strictEqual(hint("AWS_KEY", TOKENS.AWS), "AKIA…EFGH");
});

test("큰 입력도 빠르게 처리한다", () => {
  const start = Date.now();
  for (const chunk of ["a", "1", "eyJ", "a.", "a@", "a://", "0 1", "-----BEGIN "]) {
    new Masker().mask(chunk.repeat(Math.floor(300000 / chunk.length)));
  }
  assert.ok(Date.now() - start < 20000);
});
