<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.png">
    <img src="docs/logo.png" width="480" alt="garigae (가리개)">
  </picture>
</h1>

<p align="center">
  <strong>ChatGPT 같은 AI에 글을 보내기 전에, 고객 이름이나 전화번호 같은 개인정보를 자동으로 가려 주는 무료 프로그램입니다.</strong><br>
  보안 담당자가 없는 작은 회사도 AI를 안심하고 쓰게 하려고 만들었습니다.
</p>

<p align="center">
  <a href="https://martindog.github.io/garigae/"><strong>설치 없이 써 보기</strong></a> ·
  <a href="#혼자-쓰기">혼자 쓰기</a> ·
  <a href="#회사에서-쓰기">회사에서 쓰기</a> ·
  <a href="#자주-묻는-질문">자주 묻는 질문</a> ·
  <a href="#개발자용도-있어요">개발자용</a>
</p>

![왼쪽은 내가 쓴 글, 오른쪽은 이름과 전화번호가 가려져 AI가 받는 글](docs/try.png)

| 무료 | 내 PC 안에서 | 회사 전체에도 |
|---|---|---|
| 가입도 결제도 없습니다. 누구나 고쳐 쓸 수 있는 오픈소스입니다. | 검사는 모두 내 컴퓨터에서 합니다. 개발자에게 전송되는 정보는 없습니다. | 사무실 PC 한 대로 규칙을 정하고 현황을 봅니다. |

## 왜 필요한가요?

직원이 고객 명단이나 상담 내용을 AI에 붙여넣으면, 그 개인정보는 회사 밖의 AI 업체로 넘어갑니다. AI를 못 쓰게 하면 일이 느려지고, 그냥 두면 불안합니다. garigae는 **AI는 그대로 쓰면서 개인정보만 가립니다.**

- 내가 쓴 글: `홍길동 고객님(010-1234-5678)께 보낼 사과 문자를 써 줘`
- AI가 받는 글: `<NAME_1> 고객님(<PHONE_1>)께 보낼 사과 문자를 써 줘`

AI의 답변에 `<NAME_1>`이 나오면 마우스를 올려 원래 이름을 보거나, 원래 이름으로 바꿔 복사할 수 있습니다.

## 언제 가려 주나요?

| 언제 | 어떻게 되나요 |
|---|---|
| 붙여넣을 때 | 가린 글이 대신 들어갑니다. |
| 직접 쓰고 보낼 때 | 엔터나 보내기 버튼을 누르면 글 전체를 검사하고, **가린 글로 바꿔서 보냅니다.** |
| 파일을 첨부할 때 | 엑셀, 워드, 파워포인트, 한글(hwpx) 파일의 내용을 검사하고, 가린 파일로 바꿔서 첨부할 수 있습니다. |

보내기 전에 직원에게 한 번 묻거나, 아예 보내지 못하게 막을 수도 있습니다.

## 무엇을 찾나요?

| 종류 | 예 |
|---|---|
| 사람 | 이름, 전화번호, 이메일, 주소, 주민등록번호·외국인등록번호, 여권번호, 운전면허번호 |
| 돈 | 계좌번호, 카드번호, 사업자등록번호 |
| 회사 | 직접 정한 금칙어(프로젝트 이름, 거래처 이름 등), API 키와 토큰(OpenAI, Anthropic, Google, AWS, GitHub, Slack 등), 접속 주소(URL)나 설정 파일(`PASSWORD=...`)의 비밀번호 |

## 혼자 쓰기

크롬이나 엣지에 확장 프로그램을 설치하면 됩니다. 가입도, 서버도 필요 없습니다. ChatGPT, Claude, Gemini, Copilot 웹에서 동작합니다.

1. [여기를 눌러 내려받고](https://github.com/MartinDog/garigae/archive/refs/heads/main.zip) 압축을 풉니다.
2. 크롬 주소창에 `chrome://extensions`를 적고 엔터를 누릅니다. 엣지는 `edge://extensions`입니다.
3. **개발자 모드**를 켭니다.
4. **압축해제된 확장 프로그램을 로드합니다**를 누르고, 압축을 푼 폴더 안의 `extension` 폴더를 고릅니다.
5. 열려 있던 AI 화면을 새로고침합니다. `010-1234-5678`을 붙여넣거나 직접 써서 보낼 때 `<PHONE_1>`로 바뀌면 다 된 것입니다.

확장 프로그램은 압축을 푼 폴더에서 실행되므로 폴더를 지우거나 옮기지 마세요. 아직 Chrome 웹 스토어에 올리지 않아 이렇게 설치해야 합니다.

## 회사에서 쓰기

사무실 PC 한 대를 관리용으로 정하면, 회사 규칙을 모든 직원에게 똑같이 적용하고 현황을 한눈에 볼 수 있습니다. 따로 사야 하는 장비나 프로그램은 없습니다.

![현황판](docs/dashboard.png)

*가짜 내역으로 찍은 화면입니다.*

| 할 수 있는 일 | 설명 |
|---|---|
| 회사 규칙 정하기 | 종류마다 가리기, 물어보기, 막기 중에서 고릅니다. 예를 들어 주민등록번호는 아예 막습니다. 병·의원, 세무·회계, 쇼핑몰 같은 업종을 고르면 추천값이 채워집니다. |
| 사내 사전 | 프로젝트 이름이나 사내 용어를 묶음으로 적어 두고, 묶음마다 받을 PC를 정합니다. |
| 명단 막기 | 개인정보가 한 번에 많이 들어 있거나, 이름과 계좌번호가 같은 줄에 있으면 막습니다. 직원에게는 막은 이유를 알려 줍니다. |
| 미리 시험해 보기 | 규칙을 바꾸기 전에 예시 글을 넣어 어떻게 처리되는지 봅니다. 이 글은 서버로 보내지 않습니다. |
| 개발 도구에도 같은 규칙 | 개발자가 쓰는 Claude Code도 회사 규칙을 따르게 할 수 있습니다. |
| 보안 점검 | 암호화, 백업, 오래된 확장 프로그램처럼 빠진 설정을 찾아 고치는 방법과 함께 보여 줍니다. 점검한 날과 고친 것이 기록으로 남습니다. |
| 현황 보기 | 어떤 정보가 얼마나 가려졌는지, 확장 프로그램을 끈 것으로 보이는 직원이 있는지 봅니다. |
| PC별 관리 | PC마다 새 규칙이 적용됐는지, 확장 프로그램이 최신인지 봅니다. 퇴사한 직원의 PC는 연결을 끊습니다. |
| 거래처에 낼 보고서 | 한 달 현황을 A4 한 장으로 인쇄합니다. |
| 직원 안내문과 동의서 | 회사 설정이 반영된 초안을 인쇄합니다. |
| ISMS, ISMS-P 준비 | 어떤 기준에 도움이 되는지 [대응표](docs/isms-p.md)로 정리했습니다. |

### 시작하는 순서

**1. 관리용 PC에 설치하기.** 이 저장소를 [내려받아](https://github.com/MartinDog/garigae/archive/refs/heads/main.zip) 압축을 풀고, `install` 폴더의 `server-install.bat`을 더블클릭합니다. 설치 마법사가 차례로 안내합니다. 맥은 [이 방법](ReadMeForDev.md#1-관리-서버-설치-마법사)을 따르세요.

**2. 설정하기.** 설치가 끝나면 브라우저에 설정 화면이 열립니다. 관리자 비밀번호를 정하고 순서를 따라가면 직원에게 줄 주소가 나옵니다.

**3. 직원 PC에 확장 프로그램 설치하기.** 직원이 그 주소를 크롬에서 열면 이름을 적고 확장 프로그램을 설치하는 화면이 나옵니다.

![직원 PC의 확장 설치 화면](docs/join.png)

관리용 PC가 꺼져 있어도 직원 PC는 마지막으로 받은 규칙대로 계속 가립니다. 그동안의 기록은 관리용 PC가 켜지면 다시 보냅니다.

컴퓨터를 잘 아는 사람이 곁에 있으면 더 쉽습니다. 자세한 설정은 [개발자 안내](ReadMeForDev.md#관리-서버)에 있습니다.

## 개발자용도 있어요!

개발자라면 이렇게도 쓸 수 있습니다. 찾는 규칙은 확장 프로그램과 같습니다.

| | 하는 일 | 안내 |
|---|---|---|
| Claude Code 스킬 | 입력한 글에 API 키나 개인정보가 있으면 Claude에게 보내기 전에 막고, 가린 글을 클립보드에 넣어 줍니다. | [스킬 안내](skills/README.md) |
| 터미널 명령 | 로그나 설정 파일을 가려서 출력합니다. 예: `garigae error.log` | [명령 안내](ReadMeForDev.md#cli-사용법) |
| pre-commit과 CI | 키나 개인정보가 저장소에 올라가지 않게 검사합니다. | [검사 안내](ReadMeForDev.md#pre-commit과-ci) |

Claude Code를 쓴다면 아래 명령어로 설치합니다.

```
/plugin install garigae --marketplace MartinDog/garigae
```

## 자주 묻는 질문

**돈이 드나요?**
아니요. 누구나 무료로 쓰고 고칠 수 있는 오픈소스(MIT)입니다.

**혼자 쓰면 누가 제 글을 보나요?**
아니요. 가리는 일은 모두 내 컴퓨터 안에서 합니다. 개발자에게 전송되는 정보도 없습니다.

**회사에서 쓰면 사장님이 직원의 글을 볼 수 있나요?**
아니요. 관리용 PC에는 계정, AI 사이트, 정보의 종류, 처리 결과, 첨부한 파일의 수, 접속한 날짜와 IP 주소가 남습니다. 쓴 글 전체와 파일의 이름, 내용은 남지 않습니다. 회사가 정하면 `010-****-5678`처럼 일부를 가린 값까지 남기거나, 반대로 이름 없이 건수만 남길 수도 있습니다.

**직원에게 알려야 하나요?**
네. 직원의 사용 내역을 모으는 것이므로 먼저 알리고 동의를 받으세요. 안내문과 동의서 초안이 들어 있습니다. 법률 자문이 아니므로 쓰기 전에 전문가의 검토를 받으세요.

**직원이 확장 프로그램을 끄면 어떻게 하나요?**
지금은 막지 못합니다. 대신 7일 넘게 접속하지 않은 직원이 현황판에 나옵니다. 확장 프로그램이 Chrome 웹 스토어에 올라가면 회사 정책으로 끄지 못하게 할 수 있습니다.

**이것만 있으면 ISMS 인증을 받나요?**
아니요. 준비에 도움이 되는 자료를 만들어 줄 뿐, 인증을 대신하지 않습니다.

## 꼭 알아 두세요

- **모든 개인정보를 찾지는 못합니다.** "이름:"이나 "과장님" 같은 단서가 없는 이름, 번지가 없는 주소, `PASSWORD=`처럼 이름이 붙지 않은 비밀번호는 놓칠 수 있습니다. 중요한 글은 보내기 전에 한 번 더 확인하세요.
- PDF와 그림, 구버전 파일(xls, doc, hwp)은 내용을 검사하지 못합니다. 첨부하기 전에 한 번 묻습니다.
- PC의 크롬과 엣지에서만 동작합니다. 휴대폰 앱과 PC용 ChatGPT 앱에서는 동작하지 않습니다.
- 아직 초기 버전입니다. 실제 ChatGPT, Claude, Gemini, Copilot 사이트와 Windows, 맥에서는 충분히 확인하지 못했습니다. 이상한 점은 [여기](https://github.com/MartinDog/garigae/issues)에 알려 주세요. 누구나 보는 곳이니 개인정보는 적지 마세요.
- 관리용 PC는 사무실 안에서만 접속할 수 있게 하고, 외부 인터넷에서는 접속할 수 없게 하세요.

## 더 보기

- [Claude Code 스킬 안내](skills/README.md) · [개발자 안내](ReadMeForDev.md)(터미널 명령, 서버 옵션, 탐지 규칙)
- [브라우저 확장 안내](extension/README.md) · [ISMS-P 대응표](docs/isms-p.md) · [개인정보 처리방침](docs/privacy.md)
- [무엇을 보내고 무엇을 남기나](docs/data.md)(확장의 권한, 지우는 방법) · [잘못 찾는 비율과 속도](docs/measure.md)
- [변경 내용](CHANGELOG.md) · [보안 문제 알리기](SECURITY.md) · [앞으로의 계획](ROADMAP.md)

## English

**garigae** is a free, open-source (MIT) DLP (data loss prevention) tool that masks Korean personal data and secrets *before* they reach ChatGPT, Claude, Gemini or Copilot. It includes a browser extension, a self-hosted dashboard for small teams, a zero-dependency Python CLI and a Claude Code plugin. Detection runs locally. It finds names, phone numbers, addresses, resident registration numbers, bank accounts, card numbers, emails, API keys and tokens, in text and in Office attachments. See the [Claude Code skills](skills/README.md#english) and [the developer guide](ReadMeForDev.md#english).

## 라이선스

[MIT License](LICENSE)
