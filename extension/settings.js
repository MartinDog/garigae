// 설정을 읽는다. 사용자의 설정(chrome.storage.local)보다 관리자가 정한 값이 우선한다.
// 관리자가 정한 값은 브라우저 정책(chrome.storage.managed)이거나,
// 관리 서버에서 내려받은 확장에 함께 들어 있는 deploy.json이다. 둘 다 있으면 정책이 우선한다.
(function (root) {
  "use strict";
  const KEYS = ["expose", "account", "reportUrl"];

  async function load() {
    const { deployed, ...local } = await chrome.storage.local.get([...KEYS, "deployed"]);
    let managed = {};
    try {
      managed = await chrome.storage.managed.get(KEYS);
    } catch (e) {
      // 정책이 없는 브라우저.
    }
    // background.js가 deploy.json을 읽어 deployed에 넣어 둔다.
    managed = { ...(deployed && typeof deployed === "object" ? deployed : {}), ...managed };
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
