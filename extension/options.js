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
  $("sent-value").hidden = settings.collect !== "detail";
  $("sent-stat").hidden = settings.collect !== "stat";
  for (const mark of document.querySelectorAll("[data-locked]")) {
    mark.hidden = !settings.managed.includes(mark.dataset.locked);
  }
}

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
