# garigae 브라우저 확장

ChatGPT 같은 웹 챗봇에 보내기 전에 API 키와 개인정보를 가리는 크롬·엣지 확장입니다. 서버 없이 브라우저 안에서 동작하고, 관리 서버를 쓰면 회사 정책을 받아 따릅니다.

- **붙여넣을 때**: 민감정보가 있으면 가린 글을 대신 붙여넣습니다.
- **보낼 때**: 직접 입력한 민감정보가 남아 있으면 전송을 막고 그 자리에서 가립니다. 확인한 뒤 다시 보내면 됩니다.
- **같은 값에는 같은 번호**: `kim@example.com`은 한 대화에서 계속 `<EMAIL_1>`입니다.
- **답변에서 원래 값 보기**: 답변의 `<EMAIL_1>`에 마우스를 올리면 원래 값이 보입니다. 드래그해서 고르면 **원래 값으로 복사** 단추가 나옵니다.

탐지 항목은 [CLI와 같습니다](../README.md#탐지-항목).

## 대상 사이트

`chatgpt.com`, `claude.ai`, `gemini.google.com`, `copilot.microsoft.com`

> **아직 실제 사이트에서는 확인하지 못했습니다.** 이 사이트들이 쓰는 것과 같은 종류의 편집기(ProseMirror, Quill, Lexical, 일반 입력창)를 실제 크로미움에 올려 시험했습니다. 사이트의 화면 구조에 기대지 않고 붙여넣기, Enter, 버튼 클릭을 페이지 전체에서 가로채도록 만들었지만, 사이트마다 직접 확인이 필요합니다.

## 설치 (개발자 모드)

아직 Chrome 웹 스토어에 올리지 않았습니다.

회사에서 [관리 서버](../README.md#관리-서버)를 쓰면 이 방법 대신 서버의 **확장 설치 마법사**를 쓰세요. 관리자가 알려 준 주소(`http://서버-주소:8787/join/...`)를 크롬에서 열면, 이름과 보고 주소가 들어 있는 확장을 내려받아 넣는 순서를 알려 줍니다. 그렇게 넣은 확장은 함께 들어 있는 `deploy.json`의 이름과 보고 주소를 쓰고, 옵션에서 바꿀 수 없습니다.

직접 넣으려면:

1. 이 저장소를 내려받습니다.
2. 크롬에서 `chrome://extensions`를 열고 오른쪽 위의 **개발자 모드**를 켭니다.
3. **압축해제된 확장 프로그램을 로드합니다**를 누르고 `extension` 폴더를 고릅니다.

## 설정

확장 아이콘을 오른쪽 클릭해 **옵션**을 열면 종류별로 할 일, 금칙어, 계정, 보고 주소를 정할 수 있습니다. 기본값은 모든 종류를 가리고 아무것도 보고하지 않는 것입니다.

| 할 일 | 동작 |
|---|---|
| 가리기 | 표시로 바꿉니다. |
| 물어보기 | 가릴지 그대로 둘지 묻습니다. |
| 막기 | 지우기 전에는 보내거나 붙여넣지 못합니다. |
| 검사 안 함 | 찾지 않습니다. |

보고 주소가 `garigae serve`의 주소이면 그 서버의 정책을 받아 오고, 종류별로 할 일은 옵션에서 바꿀 수 없습니다. 회사 금칙어는 직원이 정한 금칙어와 함께 찾습니다. 정책을 받을 때 서버로 보내는 것은 계정뿐입니다. 서버에 연결되지 않으면 마지막으로 받은 정책을 씁니다.

## 원래 값 되돌려 보기

- 원래 값은 그 탭의 메모리에만 두고, 저장하거나 보내지 않습니다. 새로고침하거나 탭을 닫으면 되돌려 볼 수 없습니다.
- 다른 대화에서 가린 값은 보이지 않습니다. 번호가 대화마다 따로 매겨지기 때문입니다.
- 답변의 글자를 바꾸지 않고 위에 띄워 보여 줍니다. AI가 표시를 다르게 고쳐 쓰면(`EMAIL_1`처럼) 찾지 못합니다.

## 보고

보고 주소를 정하면 민감정보를 찾을 때마다 아래 내용을 그 주소로 `POST`합니다. 주소를 비워 두면 아무것도 보내지 않습니다.

```json
{
  "account": "kim",
  "site": "chatgpt.com",
  "time": "2026-12-30T09:00:00.000Z",
  "findings": [{ "category": "PHONE", "value": "010-****-5678", "result": "masked" }]
}
```

- 입력한 글 전체와 값 전체는 보내지 않습니다. 값은 `k***@example.com`, `900101-1******`, `AKIA…EFGH`처럼 일부만 보입니다.
- `result`는 처리 결과입니다. `masked`(가림), `kept`(물어보기에서 직원이 그대로 두기를 고름), `blocked`(막음) 중 하나입니다. 물어보기를 취소하면 보고하지 않습니다.
- 그대로 두기로 고른 값은 그 탭에서 다시 묻거나 보고하지 않습니다. 막은 값은 10분에 한 번만 보고합니다.
- 본문은 JSON이지만 `Content-Type`은 `text/plain`입니다. 받는 쪽에 CORS 설정이 없어도 보낼 수 있게 하기 위해서입니다.
- 받는 프로그램은 `garigae serve`입니다. 설정 마법사가 넣을 보고 주소를 알려 주고, 보고가 들어오는지 확인해 줍니다. [관리 서버](../README.md#관리-서버)를 보세요. `POST`를 받아 저장할 수 있는 다른 주소를 써도 됩니다.
- 보고에 실패해도 가림은 그대로 동작합니다.

## 회사에서 강제 적용하기

브라우저 정책으로 확장을 강제로 설치하고 설정을 잠글 수 있습니다. 이렇게 하면 직원이 확장을 끄거나 지울 수 없고, 옵션 화면의 항목도 바꿀 수 없습니다.

**먼저 필요한 것**: 강제 설치는 Chrome 웹 스토어에 올린 확장이어야 합니다(도메인에 가입하지 않은 윈도우 PC 기준). 아래의 `확장ID`는 스토어에 올리면 정해집니다.

정책 항목:

| 정책 | 하는 일 |
|---|---|
| `ExtensionInstallForcelist` | 확장을 강제로 설치하고, 끄거나 지우지 못하게 함 |
| `3rdparty.extensions.확장ID` | 확장의 설정(`actions`, `words`, `account`, `reportUrl`)을 잠금. 관리 서버의 정책보다 우선함 |
| `IncognitoModeAvailability` = `1` | 시크릿 모드 사용을 막음. 확장은 시크릿 모드에서 동작하지 않으므로 함께 설정해야 함 |

Linux 예시 (`/etc/opt/chrome/policies/managed/garigae.json`):

```json
{
  "ExtensionInstallForcelist": ["확장ID;https://clients2.google.com/service/update2/crx"],
  "IncognitoModeAvailability": 1,
  "3rdparty": {
    "extensions": {
      "확장ID": { "actions": { "RRN": "block" }, "words": ["프로젝트 가온"], "account": "kim", "reportUrl": "http://192.168.0.10:8787/report/보고키" }
    }
  }
}
```

윈도우 예시 (레지스트리, 관리자 권한):

```reg
Windows Registry Editor Version 5.00

[HKEY_LOCAL_MACHINE\SOFTWARE\Policies\Google\Chrome]
"IncognitoModeAvailability"=dword:00000001

[HKEY_LOCAL_MACHINE\SOFTWARE\Policies\Google\Chrome\ExtensionInstallForcelist]
"1"="확장ID;https://clients2.google.com/service/update2/crx"

[HKEY_LOCAL_MACHINE\SOFTWARE\Policies\Google\Chrome\3rdparty\extensions\확장ID\policy]
"account"="kim"
"reportUrl"="http://192.168.0.10:8787/report/보고키"
```

확인한 범위: Linux의 크로미움에서 `3rdparty` 정책이 설정을 잠그고 사용자의 설정보다 우선하는 것까지 확인했습니다. 강제 설치와 윈도우 레지스트리 예시는 확인하지 못했습니다. 적용한 뒤 `chrome://policy`에서 확인하세요.

강제 적용의 한계:

- 직원에게 PC의 관리자 권한이 있으면 정책을 되돌릴 수 있습니다.
- 정책을 넣지 않은 다른 브라우저, 개인 휴대폰, 개인 PC는 막지 못합니다. 엣지는 같은 정책을 `Microsoft\Edge` 아래에 넣습니다.

## 한계

**모든 민감정보를 찾아내지는 못합니다.** [CLI의 한계](../README.md#한계)가 그대로 적용되며, 확장에는 아래 한계가 더 있습니다.

- 첨부 파일(엑셀, PDF, 이미지), 끌어다 놓은 글, 음성 입력은 검사하지 않습니다.
- 입력창에 민감정보가 남아 있으면 보내기 버튼이 아닌 다른 버튼의 클릭도 한 번 막습니다. **막기**로 정한 종류는 지울 때까지 계속 막습니다.
- 사이트가 입력창을 닫힌 섀도 DOM이나 특수한 방식으로 만들면 가리지 못할 수 있습니다. 자동으로 가리지 못하면 전송을 막고 직접 지우라고 알립니다.
- 브라우저를 켠 직후 몇 초 동안은 노출로 설정한 종류도 가릴 수 있습니다.
- 대상 사이트 목록에 없는 AI 서비스에서는 동작하지 않습니다.

## 개발

```console
$ node --test extension/test/rules.test.js        # 탐지 규칙 (Python 구현과 같은 케이스)
$ cd extension/test/e2e && npm install && node run.mjs   # 실제 크로미움과 편집기 5종 (Playwright 필요)
```

탐지 규칙은 `rules.js`에 있고 `src/garigae/rules.py`와 같은 결과를 내야 합니다. 규칙을 바꿀 때는 두 파일과 `tests/cases.json`을 함께 고칩니다.
