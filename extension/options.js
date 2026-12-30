"use strict";

const NAMES = {
  PRIVATE_KEY: "개인키",
  JWT: "JWT",
  GITHUB_TOKEN: "GitHub 토큰",
  AWS_KEY: "AWS 액세스 키 ID",
  AWS_SECRET: "AWS 시크릿 액세스 키",
  URL_PASSWORD: "접속 URL의 비밀번호",
  EMAIL: "이메일",
  RRN: "주민등록번호·외국인등록번호",
  CARD: "카드번호",
  PHONE: "휴대폰 번호",
};

const $ = (id) => document.getElementById(id);

async function show() {
  const settings = await garigaeSettings.load();
  $("kinds").replaceChildren(
    ...garigae.LABELS.map((label) => {
      const row = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.value = label;
      box.checked = !settings.expose.includes(label);
      box.disabled = settings.managed.includes("expose");
      row.append(box, ` ${NAMES[label]}`);
      return row;
    })
  );
  for (const key of ["account", "reportUrl"]) {
    $(key).value = settings[key];
    $(key).disabled = settings.managed.includes(key);
  }
  for (const mark of document.querySelectorAll("[data-locked]")) {
    mark.hidden = !settings.managed.includes(mark.dataset.locked);
  }
}

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  await chrome.storage.local.set({
    expose: [...document.querySelectorAll("#kinds input:not(:checked)")].map((box) => box.value),
    account: $("account").value.trim(),
    reportUrl: $("reportUrl").value.trim(),
  });
  $("saved").textContent = "저장했습니다.";
  await show();
});

show();
