// 가린 내역을 관리자가 지정한 주소로 보내고, 관리 서버의 정책을 받아 온다.
// 프롬프트 원문과 값 전체는 보내지 않는다.
importScripts("rules.js", "settings.js");

const POLICY_EVERY = 5 * 60 * 1000;

// 관리 서버에서 내려받은 확장에는 보고 주소와 계정이 deploy.json으로 들어 있다.
// 내용 스크립트와 설정 화면도 읽을 수 있게 저장소에 옮겨 둔다. 파일이 없으면 지운다.
const deployed = (async () => {
  let values = null;
  try {
    const data = await (await fetch(chrome.runtime.getURL("deploy.json"))).json();
    values = {};
    for (const key of ["account", "reportUrl"]) {
      if (typeof data[key] === "string") values[key] = data[key];
    }
  } catch (e) {
    // 직접 설치한 확장에는 이 파일이 없다.
  }
  if (values) await chrome.storage.local.set({ deployed: values });
  else await chrome.storage.local.remove("deployed");
})();

// 정책을 받을 때 계정을 함께 보낸다. 서버는 이것으로 확장을 쓰는 계정을 센다.
// 서버가 꺼져 있으면 마지막으로 받은 정책을 계속 쓴다.
let checked = { from: "", at: 0 };
async function refreshPolicy() {
  await deployed;
  const { account, reportUrl } = await garigaeSettings.load();
  const from = garigaeSettings.policyUrl(reportUrl);
  if (!from || (checked.from === from && Date.now() - checked.at < POLICY_EVERY)) return;
  checked = { from, at: Date.now() };
  const response = await fetch(`${from}?account=${encodeURIComponent(account)}`, {
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) return;
  const { actions, files, words } = await response.json();
  await chrome.storage.local.set({ policy: { from, actions, files, words } });
}
const refresh = () => refreshPolicy().catch(() => {});

chrome.runtime.onStartup.addListener(refresh);
chrome.runtime.onInstalled.addListener(refresh);
chrome.storage.onChanged.addListener((changes) => {
  if (changes.reportUrl || changes.account) refresh();
});
chrome.runtime.onMessage.addListener((message, sender) => {
  if (!message || sender.id !== chrome.runtime.id) return;
  if (message.type === "report") report(message).catch(() => {});
  if (message.type === "policy") refresh();
});

async function report({ site, findings }) {
  await deployed;
  const { account, reportUrl } = await garigaeSettings.load();
  if (!reportUrl) return;
  await fetch(reportUrl, {
    method: "POST",
    // 받는 서버가 CORS를 설정하지 않아도 보낼 수 있는 단순 요청으로 보낸다.
    mode: "no-cors",
    headers: { "Content-Type": "text/plain;charset=UTF-8" },
    body: JSON.stringify({ account, site, time: new Date().toISOString(), findings }),
  });
}
