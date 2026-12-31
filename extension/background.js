// 가린 내역을 관리자가 지정한 주소로 보내고, 관리 서버의 정책을 받아 온다.
// 프롬프트 원문과 값 전체는 보내지 않는다.
importScripts("rules.js", "settings.js");

const POLICY_EVERY = 5 * 60 * 1000;
const VERSION = chrome.runtime.getManifest().version;
// 보내지 못한 보고는 모아 두었다가 다시 보낸다. 일부를 가린 값만 들어 있고, 원문은 여기에도 없다.
const QUEUE_MAX = 300;
const QUEUE_DAYS = 30;
// 한 번에 보내는 건수. 서버는 200건이 넘는 보고를 받지 않는다.
const CHUNK = 100;
const TIMEOUT = 10000;

// 관리 서버에서 내려받은 확장에는 보고 주소, 계정, 내려받을 때의 회사 정책이 deploy.json으로 들어 있다.
// 내용 스크립트와 설정 화면도 읽을 수 있게 저장소에 옮겨 둔다. 파일이 없으면 지운다.
const deployed = (async () => {
  let values = null;
  try {
    const data = await (await fetch(chrome.runtime.getURL("deploy.json"))).json();
    values = {};
    for (const key of ["account", "reportUrl"]) {
      if (typeof data[key] === "string") values[key] = data[key];
    }
    if (data.policy && typeof data.policy === "object") values.policy = data.policy;
  } catch (e) {
    // 직접 설치한 확장에는 이 파일이 없다.
  }
  if (values) await chrome.storage.local.set({ deployed: values });
  else await chrome.storage.local.remove("deployed");
})();

// 정책을 받을 때 계정, 확장의 버전, 지금 쓰는 정책의 번호를 함께 보낸다.
// 서버는 이것으로 확장을 쓰는 계정을 세고, 정책이 반영됐는지와 확장을 새로 넣어야 하는지를 보여 준다.
// 서버가 꺼져 있으면 마지막으로 받은 정책을 계속 쓴다.
let checked = { from: "", at: 0 };
// 옵션 화면에 보여 줄 연결 상태. ok(연결됨), network(연결하지 못함), refused(서버가 이 PC를 받지 않음), error(그 밖의 답)
const note = (from, state) => chrome.storage.local.set({ link: { from, state, at: Date.now() } });
async function refreshPolicy() {
  await deployed;
  const { account, reportUrl, policyVersion } = await garigaeSettings.load();
  const from = garigaeSettings.policyUrl(reportUrl);
  if (!from || (checked.from === from && Date.now() - checked.at < POLICY_EVERY)) return;
  checked = { from, at: Date.now() };
  const ask = (applied) =>
    fetch(`${from}?account=${encodeURIComponent(account)}&v=${VERSION}&p=${encodeURIComponent(applied)}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT),
    });
  let response;
  try {
    response = await ask(policyVersion);
  } catch (e) {
    await note(from, "network");
    throw e;
  }
  if (!response.ok) return note(from, response.status === 404 ? "refused" : "error");
  await note(from, "ok");
  const { actions, files, words, version, collect, limit, combos } = await response.json();
  await chrome.storage.local.set({ policy: { from, actions, files, words, version, collect, limit, combos } });
  // 정책이 바뀌었으면 새 정책을 쓰기 시작했다고 알린다.
  if (typeof version === "string" && version !== policyVersion) await ask(version);
}
const refresh = () => refreshPolicy().catch(() => {});

// 대기열을 고치는 일은 한 번에 하나씩 한다.
let line = Promise.resolve();
const inLine = (work) => (line = line.then(work, work));
const fresh = (item) => item && Date.now() - Date.parse(item.time) < QUEUE_DAYS * 86400000;
async function queued() {
  const { outbox } = await chrome.storage.local.get("outbox");
  return Array.isArray(outbox) ? outbox.filter(fresh) : [];
}

// 보고를 대기열에 넣는다. 서버가 꺼져 있거나 브라우저를 닫아도 남는다.
function report({ site, findings }) {
  return inLine(async () => {
    await deployed;
    const { account, reportUrl, collect } = await garigaeSettings.load();
    if (!reportUrl || !Array.isArray(findings) || !findings.length) return;
    // 서버가 값을 남기지 않기로 했으면 보내지도, 대기열에 두지도 않는다. 파일은 값 자리에 개수가 들어 있다.
    if (collect !== "detail") findings = findings.map((f) => (f.category === "FILE" ? f : { ...f, value: "" }));
    const time = new Date().toISOString();
    const items = [];
    for (let i = 0; i < findings.length; i += CHUNK) {
      items.push({ id: crypto.randomUUID(), account, site, time, findings: findings.slice(i, i + CHUNK) });
    }
    await chrome.storage.local.set({ outbox: [...(await queued()), ...items].slice(-QUEUE_MAX) });
  });
}

// 대기열의 보고를 오래된 것부터 보낸다. 관리 서버가 받았다고 답한 것만 지운다.
// 번호(id)가 같으면 서버가 한 번만 저장하므로, 답을 받지 못해 다시 보내도 건수가 늘지 않는다.
function flush() {
  return inLine(async () => {
    await deployed;
    const { reportUrl, policyVersion } = await garigaeSettings.load();
    let queue = await queued();
    if (!reportUrl) queue = []; // 보고를 껐다.
    while (queue.length) {
      let done = false;
      try {
        const response = await fetch(reportUrl, {
          method: "POST",
          // 받는 서버가 CORS를 설정하지 않아도 보낼 수 있는 단순 요청으로 보낸다.
          // 답을 읽을 수 있는 것은 관리 서버뿐이다. 다른 서버는 연결만 되면 받은 것으로 본다.
          mode: policyVersion ? "cors" : "no-cors",
          headers: { "Content-Type": "text/plain;charset=UTF-8" },
          body: JSON.stringify(queue[0]),
          signal: AbortSignal.timeout(TIMEOUT),
        });
        // 형식이 틀렸다는 답(400)을 받은 보고는 다시 보내도 받지 않는다.
        done = !policyVersion || response.ok || response.status === 400;
        if (policyVersion && response.status === 404) await note(garigaeSettings.policyUrl(reportUrl), "refused");
      } catch (e) {
        // 서버가 꺼져 있다. 다음에 다시 보낸다.
        if (policyVersion) await note(garigaeSettings.policyUrl(reportUrl), "network");
      }
      if (!done) break;
      queue = queue.slice(1);
      await chrome.storage.local.set({ outbox: queue });
    }
    if (!queue.length) await chrome.storage.local.remove("outbox");
  });
}
const send = () => flush().catch(() => {});

chrome.runtime.onStartup.addListener(() => refresh().then(send));
chrome.runtime.onInstalled.addListener(() => refresh().then(send));
chrome.storage.onChanged.addListener((changes) => {
  if (changes.reportUrl || changes.account) refresh();
});
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (!message || sender.id !== chrome.runtime.id) return;
  if (message.type === "report") report(message).then(send, send);
  // 페이지를 열 때마다 온다. 보내지 못한 보고가 있으면 이때 다시 보낸다.
  if (message.type === "policy") refresh().then(send);
  // 옵션 화면의 "연결 확인". 기다리지 않고 바로 서버에 물어본 뒤 끝났다고 알린다.
  if (message.type === "check") {
    checked = { from: "", at: 0 };
    refresh().then(send).then(() => respond(true));
    return true;
  }
});
