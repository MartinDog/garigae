// 가린 내역을 관리자가 지정한 주소로 보낸다. 프롬프트 원문과 값 전체는 보내지 않는다.
importScripts("rules.js", "settings.js");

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

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message && message.type === "report" && sender.id === chrome.runtime.id) {
    report(message).catch(() => {});
  }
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
