// 설정을 읽는다. 관리자 정책(chrome.storage.managed)이 사용자의 설정(chrome.storage.local)보다 우선한다.
(function (root) {
  "use strict";
  const KEYS = ["expose", "account", "reportUrl"];

  async function load() {
    const local = await chrome.storage.local.get(KEYS);
    let managed = {};
    try {
      managed = await chrome.storage.managed.get(KEYS);
    } catch (e) {
      // 정책이 없는 브라우저.
    }
    const pick = (key) => (key in managed ? managed[key] : local[key]);
    const expose = Array.isArray(pick("expose")) ? pick("expose") : [];
    return {
      expose: expose.filter((label) => root.garigae.LABELS.includes(label)),
      account: typeof pick("account") === "string" ? pick("account") : "",
      reportUrl: typeof pick("reportUrl") === "string" ? pick("reportUrl") : "",
      // 관리자가 정해서 사용자가 바꿀 수 없는 항목
      managed: KEYS.filter((key) => key in managed),
    };
  }

  root.garigaeSettings = { load };
})(globalThis);
