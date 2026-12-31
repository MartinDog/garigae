// 설정을 읽는다. 사용자의 설정(chrome.storage.local)보다 관리자가 정한 값이 우선한다.
// 관리자가 정한 값은 우선순위대로 셋이다.
//   1. 브라우저 정책(chrome.storage.managed)
//   2. 관리 서버에서 받은 정책(종류별 처리 방법, 첨부 파일, 금칙어. background.js가 받아 policy에 넣어 둔다)
//      서버가 꺼져 있어도 마지막으로 받은 정책을 계속 쓴다. 한 번도 받지 못했으면 설치 파일에 들어 있던 정책을 쓴다.
//   3. 관리 서버에서 내려받은 확장에 들어 있는 deploy.json(계정, 보고 주소, 내려받을 때의 정책. deployed에 넣어 둔다)
(function (root) {
  "use strict";
  const { LABELS, COMBOS } = root.garigae;
  const KEYS = ["actions", "expose", "files", "words", "account", "reportUrl"];
  // 관리자만 정하는 것. 한 번에 보내는 개인정보의 수와, 이름과 같은 줄에 있으면 막을 조합.
  const RULE_KEYS = ["limit", "combos"];
  // 가려서 보냄, 물어봄, 막음, 그대로 보냄
  const ACTIONS = ["mask", "warn", "block", "allow"];
  // 첨부 파일. 검사하고 물어봄, 검사하지 못하는 파일은 막음, 모두 막음, 그대로 둠
  const FILE_ACTIONS = ["warn", "strict", "block", "allow"];
  const isObject = (value) => Boolean(value) && typeof value === "object" && !Array.isArray(value);

  // 관리 서버의 보고 주소면 정책을 받을 주소를, 아니면 null을 돌려준다.
  function policyUrl(reportUrl) {
    try {
      const url = new URL(reportUrl);
      const match = /^\/report\/([^/]+)$/.exec(url.pathname);
      return match ? `${url.origin}/policy/${match[1]}` : null;
    } catch (e) {
      return null;
    }
  }

  // 종류마다 할 일. 모르는 값은 안전하게 가린다. 정하지 않았으면 null.
  function toActions(source) {
    if (!isObject(source.actions) && !Array.isArray(source.expose)) return null;
    const actions = isObject(source.actions) ? source.actions : {};
    const expose = Array.isArray(source.expose) ? source.expose : [];
    return Object.fromEntries(
      LABELS.map((label) => {
        if (label in actions) return [label, ACTIONS.includes(actions[label]) ? actions[label] : "mask"];
        return [label, expose.includes(label) ? "allow" : "mask"];
      })
    );
  }

  // 첨부 파일을 다루는 방법. 모르는 값이면 물어본다. 정하지 않았으면 null.
  const toFiles = (source) =>
    source.files === undefined ? null : FILE_ACTIONS.includes(source.files) ? source.files : "warn";

  // 서버의 clean_words와 같은 기준으로 거른다.
  function toWords(value) {
    const words = new Map();
    for (const item of Array.isArray(value) ? value : []) {
      const word = typeof item === "string" ? item.trim() : "";
      if (word.length >= 2 && word.length <= 50 && !words.has(word.toLowerCase())) words.set(word.toLowerCase(), word);
    }
    return [...words.values()].slice(0, 200);
  }

  // 서버의 clean_policy와 같은 범위. 모르는 값이면 쓰지 않는다.
  const toLimit = (value) => (Number.isInteger(value) && value >= 2 && value <= 1000 ? value : 0);
  const toCombos = (value) => Object.keys(COMBOS).filter((name) => Array.isArray(value) && value.includes(name));

  async function load() {
    const { deployed, policy, ...local } = await chrome.storage.local.get([...KEYS, "deployed", "policy"]);
    let managed = {};
    try {
      managed = await chrome.storage.managed.get([...KEYS, ...RULE_KEYS]);
    } catch (e) {
      // 정책이 없는 브라우저.
    }
    const fixed = { ...(isObject(deployed) ? deployed : {}), ...managed };
    const text = (key) => {
      const value = key in fixed ? fixed[key] : local[key];
      return typeof value === "string" ? value : "";
    };
    const reportUrl = text("reportUrl");
    const from = policyUrl(reportUrl);
    const bundled = isObject(deployed) && deployed.reportUrl === reportUrl && isObject(deployed.policy) ? deployed.policy : {};
    // 보고 주소를 바꾸면 예전 서버의 정책은 쓰지 않는다.
    const server = isObject(policy) && policy.from === from ? policy : from ? bundled : {};
    const policyVersion = typeof server.version === "string" ? server.version : "";
    const ruled = toActions(managed) || toActions(server);
    const ruledFiles = toFiles(managed) || toFiles(server);
    const companyWords = toWords(managed.words || server.words);
    // 브라우저 정책에 하나라도 적었으면 서버 정책의 것은 쓰지 않는다.
    const rules = RULE_KEYS.some((key) => key in managed) ? managed : server;
    return {
      actions: ruled || toActions(local) || toActions({ expose: [] }),
      files: ruledFiles || toFiles(local) || "warn",
      words: toWords([...companyWords, ...toWords(local.words)]),
      limit: toLimit(rules.limit),
      combos: toCombos(rules.combos),
      ownWords: toWords(local.words),
      companyWords: companyWords.length,
      account: text("account"),
      reportUrl,
      // 지금 쓰는 서버 정책의 번호. 번호를 주는 서버는 보고를 받았는지도 답해 준다.
      policyVersion,
      // 서버가 남기는 내용. detail이 아니면 일부를 가린 값도 보내지 않는다. 알려 주지 않는 서버는 값을 받는다.
      collect: ["stat", "basic"].includes(server.collect) ? server.collect : "detail",
      // 관리자가 정해서 사용자가 바꿀 수 없는 항목
      managed: [...(ruled ? ["actions"] : []), ...(ruledFiles ? ["files"] : []), ...["account", "reportUrl"].filter((key) => key in fixed)],
    };
  }

  root.garigaeSettings = { load, policyUrl, ACTIONS, FILE_ACTIONS };
})(globalThis);
