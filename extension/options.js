"use strict";

const ACTION_NAMES = { mask: "가리기", warn: "물어보기", block: "막기", allow: "검사 안 함" };
const FILE_NAMES = { warn: "물어보기", strict: "검사한 파일만", block: "막기", allow: "묻지 않음" };
const $ = (id) => document.getElementById(id);

async function show() {
  const settings = await garigaeSettings.load();
  $("kinds").replaceChildren(
    ...garigae.LABELS.map((label) => {
      const select = document.createElement("select");
      select.dataset.kind = label;
      select.append(...garigaeSettings.ACTIONS.map((action) => new Option(ACTION_NAMES[action], action)));
      select.value = settings.actions[label];
      select.disabled = settings.managed.includes("actions");
      const row = document.createElement("label");
      row.className = "kind";
      row.append(garigae.NAMES[label], select);
      return row;
    })
  );
  $("files").replaceChildren(...garigaeSettings.FILE_ACTIONS.map((action) => new Option(FILE_NAMES[action], action)));
  $("files").value = settings.files;
  $("files").disabled = settings.managed.includes("files");
  $("words").value = settings.ownWords.join("\n");
  $("company").hidden = !settings.companyWords;
  $("company").textContent = `회사에서 정한 금칙어 ${settings.companyWords}개도 함께 찾습니다.`;
  for (const key of ["account", "reportUrl"]) {
    $(key).value = settings[key];
    $(key).disabled = settings.managed.includes(key);
  }
  await showLink(settings);
  $("sent-value").hidden = settings.collect !== "detail";
  $("sent-stat").hidden = settings.collect !== "stat";
  for (const mark of document.querySelectorAll("[data-locked]")) {
    mark.hidden = !settings.managed.includes(mark.dataset.locked);
  }
}

// 회사 서버와 연결되어 있는지. 보고가 오지 않을 때 직원과 관리자가 원인을 짐작할 수 있게 한다.
async function showLink(settings) {
  const from = garigaeSettings.policyUrl(settings.reportUrl);
  $("link").hidden = $("check-row").hidden = !from;
  if (!from) return;
  const { link, outbox } = await chrome.storage.local.get(["link", "outbox"]);
  const state = link && link.from === from ? link.state : "";
  const waiting = Array.isArray(outbox) && outbox.length ? ` 보내지 못한 보고가 ${outbox.length}건 있습니다.` : "";
  const at = state ? ` (${new Date(link.at).toLocaleString("ko-KR")} 확인)` : "";
  $("link").className = state === "ok" || !state ? "note" : "locked";
  const text = {
    ok: "회사 서버와 연결되어 있습니다.",
    network: "회사 서버에 연결하지 못했습니다. 서버 PC가 꺼져 있거나, 서버의 주소가 바뀌었거나, 방화벽이 막고 있을 수 있습니다."
      + (from.startsWith("https") ? " 인증서를 등록했는지도 확인하세요." : "")
      + " 그동안에도 마지막으로 받은 회사 정책대로 가리고, 보고는 모아 두었다가 다시 보냅니다.",
    refused: "회사 서버가 이 PC의 연결을 받지 않습니다. 관리자가 연결을 끊었거나 보고 주소가 바뀌었습니다. 관리자에게 설치 주소를 받아 확장 프로그램을 다시 설치하세요.",
    error: "회사 서버가 오류를 답했습니다. 관리자에게 알려 주세요.",
  }[state];
  $("link").textContent = text ? text + waiting + at : "회사 서버와 연결되는지 아직 확인하지 않았습니다." + waiting;
}

$("check").addEventListener("click", async () => {
  $("check").disabled = true;
  $("link").textContent = "확인하는 중입니다.";
  try {
    await chrome.runtime.sendMessage({ type: "check" });
  } catch (e) {
    // 확장이 다시 켜지는 중이다. 저장된 상태를 그대로 보여 준다.
  }
  $("check").disabled = false;
  await showLink(await garigaeSettings.load());
});

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = {
    words: $("words").value.split("\n").map((word) => word.trim()).filter(Boolean),
    account: $("account").value.trim(),
    reportUrl: $("reportUrl").value.trim(),
  };
  const { managed } = await garigaeSettings.load();
  if (!managed.includes("actions")) {
    values.actions = Object.fromEntries(
      [...document.querySelectorAll("[data-kind]")].map((select) => [select.dataset.kind, select.value])
    );
  }
  if (!managed.includes("files")) values.files = $("files").value;
  await chrome.storage.local.set(values);
  await show();
  // 너무 짧거나 길거나 많은 금칙어는 빠진다. 빠졌으면 알려 준다.
  const asked = new Set(values.words.map((word) => word.toLowerCase())).size;
  const kept = $("words").value.split("\n").filter(Boolean).length;
  $("saved").textContent = "저장했습니다." + (kept < asked ? ` 길이나 개수가 맞지 않는 금칙어 ${asked - kept}개는 뺐습니다.` : "");
});

show();
