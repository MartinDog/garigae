// 가린 내역을 관리자가 지정한 주소로 보낸다. 프롬프트 원문과 값 전체는 보내지 않는다.
importScripts("rules.js", "settings.js");

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message && message.type === "report" && sender.id === chrome.runtime.id) {
    report(message).catch(() => {});
  }
});

async function report({ site, findings }) {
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
