# garigae 개발자 안내

터미널 명령(CLI), Claude Code 플러그인, 관리 서버의 자세한 옵션, 탐지 규칙, 개발 방법을 적었습니다. 처음이면 [README](README.md)를 먼저 보세요. 브라우저 확장의 기술적인 내용은 [extension/README.md](extension/README.md)에 있습니다.

- [설치](#설치) · [CLI](#cli-사용법) · [Claude Code 플러그인](#claude-code-플러그인) · [관리 서버](#관리-서버) · [설정](#설정)
- [탐지 항목](#탐지-항목) · [pre-commit과 CI](#pre-commit과-ci) · [비슷한 도구](#비슷한-도구와-고르는-법) · [한계](#한계) · [English](#english) · [개발](#개발)

```console
$ cat error.log | garigae
user=<EMAIL_1> phone=<PHONE_1> key=<AWS_KEY_1>
다시 로그인: <EMAIL_1>
garigae: 4개를 가렸습니다 (EMAIL 2, PHONE 1, AWS_KEY 1)
```

## 특징

- **흐름이 남는 가림**: 같은 값에는 같은 번호(`<EMAIL_1>`)가 붙어, 가린 뒤에도 로그를 읽고 분석할 수 있습니다.
- **한국형 정보**: 주민등록번호·외국인등록번호, 사업자등록번호, 계좌번호, 전화번호, 카드번호, 이름, 주소를 찾습니다. 프로젝트 이름 같은 회사 금칙어도 정할 수 있습니다. 한글이 바로 붙어 있어도(`번호는010-1234-5678입니다`) 찾습니다.
- **오탐 줄이기**: 주민등록번호는 생년월일을, 카드번호와 사업자등록번호는 검증 숫자를, 계좌번호와 이름은 앞뒤의 단서("국민은행", "과장님")를 확인합니다.
- **밖으로 보내지 않음**: 탐지는 모두 내 컴퓨터 안에서 하고, 원본을 저장하지 않습니다. 보고 주소를 설정한 브라우저 확장만 계정과 일부를 가린 값을 회사의 관리 서버로 보냅니다. 외부 의존성이 없습니다(Python 표준 라이브러리만 사용).
- **종류별 설정**: 어떤 종류를 가리고 어떤 종류를 노출할지 정할 수 있습니다. 브라우저 확장에서는 가리기, 물어보기, 막기 중에서 고릅니다.

## 설치

**CLI** (Python 3.9 이상)

```console
$ pip install git+https://github.com/MartinDog/garigae
```

**Claude Code 플러그인** (Claude Code 안에서 입력, `python3` 필요)

```
/plugin install garigae --marketplace MartinDog/garigae
```

CLI와 플러그인은 따로 설치하며, 설정 파일은 함께 씁니다. 브라우저 확장은 설정을 따로 가집니다.

## CLI 사용법

```console
$ garigae error.log             # 파일을 가려서 출력 (원본 파일은 그대로)
$ kubectl logs api | garigae    # 파이프 입력
$ garigae --clip                # 클립보드 내용을 바로 가림
$ garigae --check src/*.py      # 위치만 출력, 발견하면 종료 코드 1
$ garigae --skip EMAIL a.log    # 이번 실행에서만 특정 종류 제외
```

Linux에서 `--clip`을 쓰려면 `wl-clipboard`, `xclip`, `xsel` 중 하나가 필요합니다.

## Claude Code 플러그인

프롬프트를 보낼 때마다 자동으로 검사해, 민감정보가 있으면 Claude에게 보내지 않고 가린 버전을 클립보드에 넣어 줍니다. `/garigae:mask`로 파일을 가려서 읽게 하고, `/garigae:settings`로 가릴 종류를 정합니다.

설치 방법과 예시, 한계는 [스킬 안내](skills/README.md)에 있습니다. 회사의 관리 서버에 연결하면 회사 정책을 따릅니다. [연결하는 방법](#claude-code를-회사-서버에-연결하기)을 보세요.

## 관리 서버

브라우저 확장이 찾은 내역을 한곳에 모아 보고, 회사 정책을 모든 직원 PC에 적용하는 프로그램입니다. 사무실 PC 한 대에 설치 마법사로 설치하고, 직원 PC에는 서버가 띄워 주는 확장 설치 마법사로 확장 프로그램을 설치합니다. 데이터베이스를 따로 설치하지 않습니다.

![garigae 현황판](docs/dashboard.png)

*가짜 내역으로 찍은 화면입니다.*

### 1. 관리 서버 설치 마법사

현황판을 둘 PC에서 한 번 실행합니다. Python 확인, garigae 설치, 방화벽(Windows), 자동 실행 등록까지 차례로 묻고 진행합니다.

**Windows** — PowerShell 창에 붙여넣습니다. 저장소를 내려받았으면 `install\server-install.bat`을 더블클릭해도 됩니다.

```powershell
iwr -UseBasicParsing https://raw.githubusercontent.com/MartinDog/garigae/main/install/server-install.ps1 -OutFile "$env:TEMP\garigae-install.ps1"
powershell -ExecutionPolicy Bypass -File "$env:TEMP\garigae-install.ps1"
```

**macOS** — 터미널에 붙여넣습니다.

```sh
curl -fsSL https://raw.githubusercontent.com/MartinDog/garigae/main/install/server-install.sh | bash
```

| 단계 | 하는 일 |
|---|---|
| Python 확인 | 3.9 이상을 찾습니다. Windows에 없으면 winget으로 설치할지 묻습니다. |
| garigae 설치 | 전용 폴더에 설치합니다. Windows는 `%LOCALAPPDATA%\garigae`, macOS는 `~/.garigae`입니다. |
| 방화벽 (Windows) | 다른 PC의 보고를 받을 포트를 엽니다. 관리자 권한을 묻는 창이 뜹니다. |
| 서버 시작 | PC를 켤 때마다 창 없이 자동으로 실행되게 등록하고, 바로 실행합니다. |

이미 Python이 있고 직접 설치하려면 `pip install`한 뒤 `garigae serve`를 실행해도 됩니다. 자동 실행은 `garigae autostart on`으로 등록하고 `garigae autostart off`로 지웁니다.

### 2. 설정 마법사

설치가 끝나면 브라우저에 설정 마법사가 열립니다. 열리지 않으면 터미널에 나온 주소를 직접 엽니다.

| 단계 | 하는 일 |
|---|---|
| 1. 관리자 | 현황판에 로그인할 관리자의 아이디와 비밀번호를 정합니다. |
| 2. 보고를 받을 PC | 이 PC의 보고만 받을지, 사내 다른 PC의 보고도 받을지 고릅니다. 다른 PC의 보고를 받으면 따로 끄지 않는 한 [HTTPS](#https)로 암호화합니다. 내역을 보관할 기간, 기록할 내용, 업종도 정합니다. 업종을 고르면 [정책](#정책)이 그 업종의 추천값으로 시작합니다. |
| 3. 확장 연결 | 직원 PC에서 열 주소를 보여 주고, 첫 보고가 들어오는지 확인합니다. |

![설정 마법사](docs/setup-connect.png)

설정을 바꾸거나 비밀번호를 잊었으면 `garigae serve --setup`으로 마법사를 다시 엽니다. 서버를 끄려면 `garigae serve --stop`을 실행합니다.

### 3. 직원 PC의 확장 설치 마법사

직원 PC의 크롬에서 설정 마법사가 알려 준 주소(`http://서버-주소:8787/start#...`, HTTPS를 껐으면 `/join/...`)를 엽니다. HTTPS를 켠 서버라면 인증서를 등록하는 화면이 먼저 나옵니다. 왼쪽 메뉴의 **확장 프로그램**에도 같은 주소가 있습니다.

| 단계 | 하는 일 |
|---|---|
| 1. 내려받기 | 이름을 적으면, 그 이름과 그 PC만 쓰는 보고 주소, 지금의 회사 정책이 들어 있는 확장을 내려받습니다. |
| 2. 크롬에 설치하기 | 압축을 풀고 `chrome://extensions`에서 폴더를 고릅니다. 화면이 순서를 알려 줍니다. |
| 3. 확인 | 챗봇에 가짜 전화번호를 보내면, 서버가 보고를 받았는지 바로 보여 줍니다. |

![확장 설치 마법사](docs/join.png)

이렇게 설치한 확장은 이름과 보고 주소를 옵션에서 바꿀 수 없습니다. 보고 주소가 PC마다 달라서, 서버는 확장이 보낸 이름이 아니라 설치할 때 적은 이름으로 기록하고, 관리자는 PC 한 대의 연결만 끊을 수 있습니다. 회사 정책이 함께 들어 있어 서버에서 정책을 처음 받기 전에도 그 정책대로 가립니다. 크롬은 웹 스토어에 없는 확장을 프로그램이 대신 설치하지 못하게 막기 때문에, 폴더를 고르는 단계는 사람이 직접 해야 합니다. 직원이 확장을 지우지 못하게 하려면 [회사에서 강제 적용하기](extension/README.md#회사에서-강제-적용하기)를 보세요.

### 현황판

날짜별 건수, 유형별 비중, 종류·계정·사이트별 순위, 최근 내역을 봅니다. 기간(날짜를 직접 고를 수도 있습니다), 계정, 종류, 사이트로 걸러 볼 수 있습니다. 바로 앞의 같은 기간보다 늘었는지 줄었는지는 그 기간의 내역이 모두 남아 있을 때만 나옵니다.

- **탐지 내역**: 최근 내역을 표로 보고, 전체를 CSV로 내려받습니다.
- **확장 프로그램**: 설치 주소와 PC별 연결 상태를 봅니다. 7일 넘게 접속하지 않은 PC는 확장이 꺼졌거나 지워졌을 수 있어 위쪽의 종에도 알립니다.

| 상태 | 뜻과 할 일 |
|---|---|
| 연결됨 | 최근에 접속했고, 확장과 정책이 모두 최신입니다. |
| 정책 미반영 | 바꾼 정책을 아직 받지 못했습니다. 그 PC에서 AI 서비스를 열면 5분 안에 받습니다. |
| 업데이트 필요 | 확장이 서버가 나눠 주는 것보다 예전 버전입니다. 설치 주소에서 다시 내려받아 넣습니다. |
| 확인 필요 | 7일 넘게 접속하지 않았습니다. |
| 설치 전 | 확장을 내려받았지만 아직 접속한 적이 없습니다. 30일이 지나면 목록에서 지웁니다. |

퇴사한 직원의 PC는 **연결 끊기**를 누릅니다. 그 PC의 확장은 보고도, 정책 받기도 못 하게 됩니다(확장은 마지막으로 받은 정책대로 계속 가립니다). 설치 주소가 밖으로 알려졌으면 **설치 주소 새로 만들기**를 누릅니다. 이미 설치한 확장은 그대로 동작합니다.

0.8.0까지의 확장은 모든 PC가 같은 주소(공용 보고 주소)로 보고합니다. 목록에 "공용 주소"로 나오며 한 대씩 끊을 수 없습니다. 설치 주소에서 확장을 다시 설치하면 PC마다 따로 끊을 수 있고, 모두 다시 설치한 뒤 **공용 보고 주소 새로 만들기**를 누르면 예전 주소는 쓸 수 없게 됩니다. [브라우저 정책](extension/README.md#회사에서-강제-적용하기)으로 배포할 때는 지금도 공용 보고 주소를 씁니다.

| | 내용 |
|---|---|
| 저장하는 것 | 계정, 사이트, 종류, 일부를 가린 값(`010-****-5678`), 처리 결과(가림, 가리지 않음, 막음), 파일을 첨부하거나 막은 사실과 파일 수(가려서 첨부, 원본 첨부, 검사하지 못한 파일 첨부, 첨부 차단), 보낸 PC의 IP 주소, 받은 시각, PC별로 확장이 접속한 시각과 확장의 버전, 적용 중인 정책의 번호 |
| 저장하지 않는 것 | 입력한 글 전체, 값 전체, 첨부 파일의 이름과 내용, AI의 답변, 관리자 비밀번호의 원문, PC별 보고 주소의 키(해시만 저장) |

무엇을 남길지는 설정 마법사와 **시스템 관리**의 "기록할 내용"에서 고릅니다.

| 수준 | 남기는 것 |
|---|---|
| 집계형 | 날짜, 사이트, 종류, 처리 결과별 건수. 계정, 시각, IP 주소, 값은 남기지 않습니다. |
| 기본형 (기본값) | 집계형 + 계정, 시각, IP 주소. 값은 남기지 않습니다. |
| 상세형 | 기본형 + 일부를 가린 값(`010-****-5678`) |

위 표의 "저장하는 것"은 상세형일 때입니다. 0.8.0까지 설치한 서버는 하던 대로 상세형입니다. 덜 남기도록 바꾸면 이미 받아 둔 내역에서도 그만큼 지우고, 확장은 일부를 가린 값을 보내지도 않습니다. PC별 연결 상태(이름, 마지막 접속, 버전)는 어느 수준에서나 따로 남깁니다. 집계형도 받은 날짜와 연결 상태가 남으므로 완전한 익명은 아닙니다. 직원이 동의했더라도 글에 들어 있는 고객이나 지원자의 정보까지 모을 근거가 되지는 않으니, 필요한 만큼만 남기세요.

서버는 확장이 보낸 값을 그대로 믿지 않습니다. 종류마다 정해진 "일부를 가린 모양"(`010-****-5678`, `k***@example.com` 등)일 때만 값을 저장하고, 아니면 종류와 처리 결과만 남깁니다. 확장이 고장 나거나 누가 흉내 내어 원문을 보내도 서버에 남지 않게 하려는 것입니다.
| 보관 기간 | 내역은 기본 90일, 접속 기록과 이름이 없는 집계는 기본 3년. [관리](#관리)에서 바꿈 |
| 저장 위치 | 설정 파일이 있는 폴더의 `reports.db`와 `server.json` (`--data`로 변경) |

나머지 옵션은 `garigae serve --help`로 볼 수 있습니다.

### 정책

왼쪽 메뉴의 **정책 관리**에서 종류별 처리 방법과 회사 금칙어를 정합니다. 직원 PC의 확장이 받아 가서 따르며, 보통 10분 안에 적용됩니다. 서버가 꺼져 있으면 마지막으로 받은 정책을 계속 씁니다.

| 처리 방법 | 동작 |
|---|---|
| 가리기 (기본) | `<PHONE_1>` 같은 표시로 바꿔서 보냅니다. |
| 물어보기 | 가릴지 그대로 보낼지 직원에게 묻습니다. 가리지 않기를 고르면 현황판에 "가리지 않음"으로 남습니다. |
| 막기 | 지우기 전에는 보내거나 붙여넣지 못합니다. |
| 검사 안 함 | 찾지 않고 그대로 보냅니다. |

파일은 첨부하기 전에 검사해 직원에게 묻거나(기본), 아예 첨부하지 못하게 막습니다. 엑셀(xlsx), 워드(docx), 파워포인트(pptx), 한글(hwpx), CSV와 텍스트 파일을 읽을 수 있고, 가린 파일을 첨부할 수 있습니다. **막기**로 정한 종류가 들어 있으면 첨부하지 못하고, **가리기**로 정한 종류가 들어 있으면 가려야 첨부할 수 있습니다. 파일 이름도 검사해서 가립니다. PDF, 그림, 구버전 파일(xls, doc, hwp)은 검사하지 못하고 묻기만 합니다. 첨부하거나 막은 사실과 파일 수는 현황판에 따로 나오고, 파일의 이름과 내용, 파일에서 찾은 것은 보고하지 않습니다. **묻지 않음**으로 정하면 아무것도 보고하지 않습니다.

**업종별 추천**에서 업종을 골라 **이 업종으로 채우기**를 누르면 종류별 처리 방법과 첨부 파일 처리가 채워집니다. 저장을 눌러야 적용되고, 채운 뒤에 고쳐도 됩니다. 처음 정할 때의 출발점이며 법률 자문이 아닙니다.

| 업종 | 막는 것 | 첨부 파일 |
|---|---|---|
| 일반 사무 | 없음. 모두 가립니다. | 물어보기 |
| 병·의원, 약국 | 주민등록번호, 여권번호, 운전면허번호 | 검사한 파일만 |
| 세무·회계·법무 | 주민등록번호, 여권번호, 운전면허번호, 카드번호 | 검사한 파일만 |
| 쇼핑몰, 고객 상담 | 주민등록번호, 카드번호 | 물어보기 |
| 소프트웨어 개발 | 개인키. 이메일은 물어봅니다. | 물어보기 |

**사내 사전**은 금칙어를 묶음으로 나눈 것입니다. 묶음마다 이름, 말, 받을 PC를 정합니다. 묶음은 20개까지 만들 수 있고, PC 한 대가 받는 말은 금칙어와 합쳐 200개까지입니다.

- 받을 PC를 고른 묶음은 [PC별 주소](#3-직원-pc의-확장-설치-마법사)로 설치한 확장에만 줍니다. 공용 주소로 보고하는 PC는 이름을 스스로 알려 주므로 주지 않습니다.
- 확장은 받은 말만 알고, 묶음의 이름이나 다른 PC가 무엇을 받는지는 알지 못합니다.
- 현황판의 "정책 미반영"은 PC마다 그 PC가 받아야 할 정책과 비교합니다.
- 접속 기록에는 말의 수와 받는 PC의 수만 남고, 말 자체는 남지 않습니다.
- 사전은 받는 PC에 그대로 저장됩니다. 직원 명단이나 거래처 목록을 통째로 넣지 마세요. 말이 30개를 넘는 묶음을 모든 PC에 주려고 하면 화면이 알려 줍니다.

**명단을 통째로 보내는 것 막기**는 두 가지이며 처음에는 꺼져 있습니다. 걸리면 가리지 않고 막고, 직원에게 이유를 알려 줍니다. 확장 0.11.0부터 적용됩니다.

| 정책 | 동작 |
|---|---|
| 한 번에 개인정보가 N건 이상이면 막기 | N은 2에서 1000 사이. "한 번"은 전송 한 번, 붙여넣기 한 번, 파일 하나이고 글과 파일은 따로 셉니다. "한 건"은 서로 다른 값 하나여서 같은 전화번호가 100번 나와도 1건입니다. 입력창에 이미 가려 둔 표시(`<PHONE_1>`)도 셉니다. |
| 이름과 다른 정보가 같은 줄에 있으면 막기 | 이름과 연락처(전화번호, 이메일), 이름과 계좌번호, 이름과 주민등록번호·여권번호·운전면허번호. 같은 줄(표에서는 같은 행)에 있을 때만 걸립니다. |

- 세는 종류는 이메일, 주민등록번호·외국인등록번호, 여권번호, 카드번호, 계좌번호, 운전면허번호, 전화번호, 이름, 주소입니다. 키, 비밀번호, 사업자등록번호, 금칙어는 세지 않습니다. "검사 안 함"으로 둔 종류도 세지 않습니다.
- 여러 번에 나눠 보내면 걸리지 않습니다. 검사하지 못하는 파일과, 가리개가 찾지 못한 이름도 세지 못합니다.
- 서버에 새로 보고하는 것은 없습니다. 막힌 개인정보는 전처럼 "차단"으로 보고합니다.

**저장하기 전에 확인하기**에서 바꾼 것을 미리 봅니다.

- **바꾼 것과 지난 기록**: 바꾼 종류마다 지난 30일에 그 종류가 들어 있던 횟수와 계정 수를 보여 줍니다(집계형에서는 횟수만). 지난 기록을 센 것이며 예측이 아닙니다. 조합 정책은 어느 줄에 있었는지를 받지 않아 지난 기록으로 알 수 없습니다.
- **시험해 보기**: 예시 글을 넣으면 화면에서 고른 정책(저장하기 전의 것 포함)으로 막는지, 묻는지, 가리는지와 그 이유, 가린 글, 찾은 값을 보여 줍니다. 확장과 같은 `rules.js`를 관리자의 브라우저에서 돌리며, 글은 서버로 보내지 않습니다.

Claude Code 플러그인은 [서버에 연결한 PC](#claude-code를-회사-서버에-연결하기)에서 이 정책을 따릅니다. 터미널의 `garigae` 명령은 이 정책을 받지 않고, PC마다 [설정](#설정)에서 정합니다.

### Claude Code를 회사 서버에 연결하기

개발자가 자기 PC의 터미널에서 한 번 실행합니다. 명령은 현황판의 **확장 프로그램 > Claude Code를 쓰는 개발자 PC 연결**에 설치 주소와 인증서 지문까지 채워져 나옵니다. [CLI](#설치)가 설치되어 있어야 합니다.

```console
$ garigae link "http://192.168.0.10:8787/start#설치키" --name 김개발 --fingerprint AB:CD:…
연결했습니다. 다음 프롬프트부터 회사 정책을 따릅니다.
$ garigae link          # 지금 상태 보기
$ garigae link --off    # 연결 끊기
```

- 이 명령에는 설치 주소가 들어 있습니다. 채팅 AI에 붙여넣지 말고 터미널에서 직접 실행하세요.
- 연결하면 그 PC만 쓰는 키를 받습니다. 현황판의 연결 상태에 "이름 (Claude Code)"로 나오고, 관리자가 그 PC만 끊을 수 있습니다.
- 회사 정책이 그 PC의 설정(`garigae config`)보다 먼저입니다. 금칙어는 회사의 것과 그 PC의 것을 함께 찾습니다.
- 훅은 글을 바꿔 줄 수 없습니다. "가리기"와 "물어보기"는 원래 글을 막고 가린 글을 클립보드에 넣어 줍니다. "막기"와 건수·조합 정책에 걸린 글은 이유와 줄 번호를 알려 주고, 가린 글도 주지 않습니다.
- 정책은 5분에 한 번 받습니다. 서버가 꺼져 있으면 마지막으로 받은 정책을 쓰고, 하루 넘게 받지 못하면 안내에 알려 줍니다. 서버가 꺼졌다고 Claude Code를 막지 않습니다.
- HTTPS를 쓰는 서버는 인증서의 지문이 연결할 때 확인한 것과 같을 때만 요청을 보냅니다. 인증서를 새로 만들면 다시 연결해야 합니다.
- 서버 주소, 키, 받은 정책은 설정 파일 옆의 `company.json`에 저장합니다(그 사용자만 읽을 수 있게).
- 서버에 보내는 것은 이름, 플러그인의 버전, 쓰고 있는 정책의 번호입니다. 찾은 것은 보내지 않습니다.

**Claude Code에서 찾은 것도 보고받기**는 정책 관리에서 켭니다. 처음에는 꺼져 있습니다. 켜면 찾은 종류와 처리 결과(가림, 막음)를 보내고, 현황판과 월간 보고서에 "Claude Code"로 나옵니다. 값, 프롬프트의 내용, 프로젝트 이름, 파일 경로는 보내지 않습니다. 서버에 닿지 않으면 100건, 30일까지 모아 두었다가 보냅니다. 직원의 업무 기록이 늘어나므로 켜기 전에 고지·동의서를 새로 받으세요.

개발자는 플러그인을 끄거나 `garigae link --off`로 연결을 끊을 수 있습니다. 그러면 현황판에는 오래 접속하지 않은 PC("확인 필요")로 보입니다. 프롬프트 입력만 검사하며, Claude가 도구로 직접 읽는 파일은 검사하지 않습니다.

### 보안 점검

왼쪽 메뉴의 **보안 점검**은 관리자에게만 보입니다. 서버가 설정을 살펴보고 항목마다 지금의 상태와 고치는 방법을 보여 줍니다.

| 살펴보는 것 | 고쳐야 한다고 보는 경우 |
|---|---|
| 서버 | HTTPS를 쓰지 않음, 인증서가 만료됐거나 30일 안에 만료됨, 서버 PC의 주소가 바뀜, 백업이 꺼져 있거나 실패했거나 내역과 같은 디스크에 있음, 접속 기록이 고쳐짐, 내역을 기한 없이 보관함 |
| 직원 PC | 설치한 PC가 없음, 공용 주소로 보고함, 확장이 예전 버전임, 정책을 받지 못함, 7일 넘게 접속하지 않음 |
| 정책 | "검사 안 함"으로 둔 종류가 있음, 첨부 파일을 묻지 않고 그대로 첨부함 |

서버가 알 수 없는 다섯 가지(고지와 동의, 서버 PC 잠금, 주소 고정, 백업 따로 보관, 퇴사자 정리)는 관리자가 직접 확인하고 표시합니다.

**지금 결과를 기록으로 남기기**를 누르면 접속 기록에 "보안 점검"으로 남습니다. 남은 문제, 지난 기록 뒤에 고친 것, 직접 확인한 것이 들어갑니다. 한 번도 점검하지 않았거나 30일이 지나면 종으로 알리고, 월간 보고서에 마지막 점검일이 나옵니다.

이 점검은 가리개의 설정만 봅니다. 서버 PC의 운영체제나 네트워크의 취약점 진단을 대신하지 않습니다.

### 관리

왼쪽 메뉴의 **사용자 관리**에서 사용자를, **시스템 관리**에서 보관 기간, 백업, HTTPS, 접속 기록을 다룹니다. 자기 비밀번호는 오른쪽 위의 **내 계정**에서 바꿉니다.

![시스템 관리 화면](docs/admin.png)

| | 내용 |
|---|---|
| 사용자 | 관리자는 모든 것을 하고, 열람자는 현황판, 탐지 내역, 확장 연결 상태, 월간 보고서, 고지·동의서만 봅니다. |
| 접속 기록 | 로그인, 내역 조회와 내려받기, 정책과 권한 변경을 누가 언제 어느 IP에서 했는지 남깁니다. 중간의 기록을 고치거나 지우면 화면에 알립니다. CSV로 내려받을 수 있습니다. |
| 보관 기간 | 내역과 접속 기록의 기간을 따로 정합니다. |
| 백업 | 하루에 한 번 `backups` 폴더에 남기고, 최근 7개를 둡니다. |

예전 버전에서 올렸으면 아이디 `admin`과 쓰던 비밀번호로 로그인합니다.

```console
$ garigae backup                      # 지금 백업
$ garigae backup --to D:\garigae백업    # 앞으로 다른 디스크에 백업
$ garigae backup --restore 파일.zip     # 되돌리기 (서버를 끄고 실행)
```

백업 파일은 암호화하지 않습니다. 내역이 그대로 들어 있으니 아무나 열 수 없는 곳에 두세요.

### HTTPS

설정 마법사에서 **사내의 다른 PC에서도 받기**를 고르면 인증서를 만들어 HTTPS를 켭니다(체크를 풀어 끌 수 있습니다). 서버 PC에는 인증서를 등록하는 확인 창이 뜹니다. 인증서를 만들 도구(`cryptography` 패키지나 `openssl`)가 없으면 켜지 못하고, 마법사와 현황판의 종에 알립니다. 설치 마법사(`server-install`)는 `cryptography`를 함께 설치합니다.

이미 HTTP로 쓰고 있는 서버는 자동으로 바꾸지 않습니다. 직원 PC마다 인증서를 등록해야 하기 때문입니다. 바꾸려면 서버 PC에서 실행합니다.

```console
$ garigae https on       # 인증서를 만들고 HTTPS로 다시 시작
$ garigae https status   # 지문과 만료일 보기
$ garigae https off
```

그다음 직원 PC마다 현황판의 설치 주소를 열면 인증서를 등록하는 화면이 먼저 나옵니다. **화면에 나온 지문이 시스템 관리 화면의 지문과 같은지 확인하고** 등록하세요. 이미 설치한 확장은 인증서만 등록하면 그대로 쓸 수 있지만, 등록하기 전까지는 보고가 도착하지 않습니다.

인증서는 약 2년 3개월 뒤에 만료됩니다. 30일 전부터 현황판의 종과 시스템 관리 화면이 알려 줍니다. `garigae https on`을 다시 실행하고 직원 PC마다 인증서를 다시 등록하세요.

### 서버 PC의 주소가 바뀌었을 때

직원 PC의 확장에는 설치할 때의 서버 주소(IP)가 들어 있습니다. 공유기가 서버 PC에 다른 주소를 주면 모든 PC의 보고와 정책 받기가 멈춥니다. 그래서 **공유기의 설정에서 서버 PC의 주소를 고정해 두세요**(DHCP 고정 할당). 지금 쓰는 주소는 시스템 관리의 "이 PC의 주소"에 나옵니다.

주소가 바뀌면 현황판의 종이 알려 줍니다. 그동안에도 직원 PC는 마지막으로 받은 정책대로 가리고, 보고는 30일까지 모아 둡니다.

| 방법 | 할 일 |
|---|---|
| 예전 주소로 되돌리기 (권장) | 공유기에서 서버 PC에 예전 주소를 고정해 주고 서버 PC를 다시 켭니다. 직원 PC는 손대지 않아도 됩니다. |
| 새 주소를 계속 쓰기 | 시스템 관리에서 **새 주소를 계속 쓰기**를 누르고, 직원 PC마다 설치 주소에서 확장을 다시 설치합니다. HTTPS를 쓰면 먼저 `garigae https on`으로 인증서를 새로 만듭니다. |

### 서버 PC를 바꿀 때

백업 파일 하나에 내역, 설정, 사용자, PC별 보고 주소, 인증서가 모두 들어 있습니다.

1. 예전 PC에서 `garigae backup`을 실행하고, 나온 파일을 새 PC로 옮깁니다. PC가 고장 났으면 `backups` 폴더의 가장 최근 파일을 씁니다.
2. 새 PC에 garigae를 설치하고, 서버를 끈 채로 `garigae backup --restore 파일.zip`을 실행합니다.
3. 공유기에서 새 PC에 예전 PC의 주소를 줍니다. 명령이 그 주소를 알려 줍니다.
4. 서버를 켜고 현황판의 **확장 프로그램**에서 PC들이 다시 접속하는지 봅니다.

주소를 같게 할 수 없으면 위의 "새 주소를 계속 쓰기"를 따릅니다. 관리자 비밀번호를 잊었으면 서버 PC에서 `garigae serve --setup`으로 다시 정합니다.

### ISMS-P 대응

어느 인증기준에 도움이 되고 회사가 직접 할 일은 무엇인지 [ISMS-P 대응표](docs/isms-p.md)에 정리했습니다. garigae를 설치했다고 인증을 받는 것은 아닙니다.

### 월간 보고서

현황판의 **월간 보고서**에서 한 달의 현황을 A4 한 장으로 만들어 인쇄하거나 PDF로 저장합니다. 거래처가 AI 보안 현황을 물을 때 내는 용도입니다. 적용 계정 수, 종류별 처리 방법과 결과별 건수, 서비스별 건수, 운영 방식과 보호되지 않는 범위가 들어가고, 직원 이름과 값은 들어가지 않습니다. 인증서가 아니며, ISMS나 ISMS-P 인증을 대신하지 않습니다.

![월간 보고서](docs/monthly.png)

*가짜 내역으로 찍은 화면입니다.*

### 고지·동의서

현황판의 **고지·동의서**에서 직원에게 줄 안내문과 개인정보 수집·이용 동의서를 인쇄합니다. 회사 이름, 지금의 정책, 실제로 기록하는 항목과 보관 기간이 반영되어 있습니다. **법률 자문이 아닌 초안이므로 쓰기 전에 전문가의 검토를 받으세요.** 양식의 "기록하는 것"은 고른 수준(집계형, 기본형, 상세형)에 맞춰 나옵니다. 0.6.0부터 파일을 첨부한 사실을, 0.9.0부터 확장의 버전과 적용 중인 정책의 번호, 첨부한 파일을 가렸는지를 더 기록합니다. 예전 양식으로 동의를 받았으면 새 양식으로 다시 알리고 동의를 받으세요.

쓰기 전에 알아 둘 점:

- **사내망에서만 쓰세요.** 외부 인터넷에서 접속할 수 없게 하세요.
- HTTPS를 끄면 같은 네트워크에서 비밀번호와 내역을 엿볼 수 있습니다. 0.8.0까지 설치한 서버는 HTTP이니 [HTTPS를 켜세요](#https). 인증 기관에서 받은 인증서가 있으면 `--cert`와 `--key`로 넣습니다.
- 설정 마법사의 주소는 서버를 실행한 사람만 알 수 있고, 설정을 마치면 쓸 수 없게 됩니다.
- 서버가 꺼져 있는 동안의 보고는 확장이 브라우저 안에 모아 두었다가(30일, 300건까지) 서버가 켜지면 다시 보냅니다. 같은 보고가 두 번 와도 한 번만 셉니다. 다시 보내는 것은 직원이 AI 서비스를 열거나 다음 보고가 생길 때입니다. 0.8.0까지의 확장은 다시 보내지 않습니다.
- 서버가 꺼져 있어도 확장은 마지막으로 받은 정책대로 계속 동작합니다. 서버가 꺼졌다고 AI 사용을 막지는 않습니다.
- 정책에는 전자서명이 없습니다. 서버 PC나 직원 PC의 관리자 권한을 가진 사람은 정책을 바꿀 수 있습니다.
- PC의 보고 주소를 아는 사람은 그 PC의 이름으로 가짜 보고를 보내고, 정책과 금칙어 목록을 볼 수 있습니다. 금칙어와 사내 사전은 직원 PC에도 저장되니, 직원이 알면 안 되는 말은 넣지 마세요. 받을 PC를 고른 묶음은 그 PC의 보고 주소로만 볼 수 있습니다. 보고 주소로는 현황판을 볼 수 없습니다.
- 설치 주소를 아는 사람은 아무 이름으로나 확장을 내려받을 수 있습니다. 서버는 그 이름이 본인인지 확인하지 못합니다. 확장 설치 키를 내준 기록이 접속 기록에 남으니, 모르는 이름이 있으면 연결을 끊으세요.
- 확장 버전과 정책 번호는 확장이 스스로 알려 주는 값입니다. 확장을 고친 사람은 속일 수 있습니다. [브라우저 정책](extension/README.md#회사에서-강제-적용하기)으로 설정을 잠근 PC는 서버 정책 대신 그 설정을 쓰지만, 목록에는 서버 정책의 번호가 나옵니다.
- HTTP를 쓰면 같은 네트워크의 공격자가 정책을 바꿔치기해 검사를 끌 수도 있습니다. HTTPS를 켜거나 [브라우저 정책](extension/README.md#회사에서-강제-적용하기)으로 설정을 잠그세요.
- 적용 계정 수는 설치할 때 적은 이름을 센 것입니다. 한 사람이 PC 두 대에서 같은 이름을 쓰면 하나로 셉니다.
- 다른 PC의 보고를 받으려면 서버 PC의 방화벽에서 포트(기본 8787)를 열어야 할 수 있습니다.
- 보고가 오지 않으면 직원 PC의 확장 옵션에서 **연결 확인**을 누릅니다. 서버에 닿지 않는지, 관리자가 연결을 끊었는지 알려 줍니다.
- 직원의 사용 내역을 모으는 기능입니다. 직원에게 알리고, 개인정보 보호 관련 법에 맞는지 확인한 뒤 쓰세요.
- Linux에서 확인했습니다. Windows와 macOS의 설치 마법사와 자동 실행, 인증서 등록, 그리고 다른 PC에서 사내망 주소로 보내는 보고는 아직 실제 PC에서 확인하지 못했습니다. 문제가 있으면 이슈로 알려 주세요.

## 설정

기본값은 모든 종류를 가리는 것입니다. 설정은 CLI와 플러그인에 함께 적용됩니다.

```console
$ garigae config                       # 현재 설정 보기
$ garigae config --expose EMAIL,PHONE  # 가리지 않고 노출
$ garigae config --mask EMAIL          # 다시 가림
$ garigae config --reset               # 모두 가림 (기본값). 금칙어는 남음
$ garigae config --word "프로젝트 가온"   # 금칙어 추가
$ garigae config --unword "프로젝트 가온" # 금칙어 삭제
```

설정 파일은 `~/.config/garigae/config.json`입니다(Windows는 `%APPDATA%\garigae\config.json`). 직접 고쳐도 됩니다.

```json
{ "expose": ["EMAIL", "PHONE"], "words": ["프로젝트 가온"] }
```

`GARIGAE_CONFIG` 환경 변수로 다른 경로를 지정할 수 있습니다. 저장소 안의 파일은 설정으로 읽지 않으므로, 내려받은 프로젝트가 보호를 몰래 끌 수 없습니다.

## 탐지 항목

| 종류 | 대상 | 예시 (가짜 값) |
|---|---|---|
| `PRIVATE_KEY` | PEM·PGP 개인키 | `-----BEGIN ... PRIVATE KEY-----` |
| `JWT` | JWT | `eyJhbGci...` |
| `GITHUB_TOKEN` | GitHub 토큰 | `ghp_...`, `github_pat_...` |
| `AWS_KEY` | AWS 액세스 키 ID | `AKIA...` |
| `AWS_SECRET` | AWS 시크릿 액세스 키 | `aws_secret_access_key = ...` |
| `API_KEY` | OpenAI·Anthropic·Google·Slack·Hugging Face·Stripe·GitLab·Groq·Perplexity·xAI·NVIDIA·SendGrid·npm 등의 키, HTTP 헤더의 인증 토큰, "API 키:", "토큰은", "인증키", "Client Secret" 같은 말 뒤에 온 16자 이상의 키(글자와 숫자가 섞인 것) | `sk-...`, `Authorization: Bearer ...`, `API 키: a1B2...` |
| `URL_PASSWORD` | 접속 URL의 비밀번호 | `postgres://app:비밀번호@db/x` |
| `PASSWORD` | 설정이나 코드에서 이름이 붙은 비밀번호·비밀값 | `DB_PASSWORD=...`, `"password": "..."`, `비밀번호: ...` |
| `EMAIL` | 이메일 | `kim@example.com` |
| `RRN` | 주민등록번호·외국인등록번호 | `900101-1234567` |
| `PASSPORT` | 앞에 "여권"이 있는 여권번호 | `여권번호: M12345678`, 표의 "여권번호" 칸 |
| `CARD` | 카드번호 | `4111 1111 1111 1111` |
| `BRN` | 사업자등록번호 | `123-45-67891` |
| `ACCOUNT` | 은행 이름이나 "계좌"가 앞뒤에 있는 계좌번호 | `국민은행 123456-01-234567` |
| `DRIVER` | 운전면허번호 | `11-23-123456-78`, `면허번호 112312345678` |
| `PHONE` | 국내 휴대폰 번호와 유선전화 | `010-1234-5678`, `02-123-4567` |
| `NAME` | 단서가 있는 한국 이름 | `성명: 홍길동`, `홍길동 과장님`, 표의 "성명" 칸 |
| `ADDRESS` | 도로명이나 번지가 있는 국내 주소 | `서울시 강남구 테헤란로 123, 4층`, 표의 "주소" 칸 |
| `WORD` | 직접 정한 금칙어 (2~50자, 200개까지) | `프로젝트 가온` |

## pre-commit과 CI

`--check`는 값을 출력하지 않고 `파일:줄: 종류`만 출력하며, 발견하면 종료 코드 1로 끝납니다.

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/MartinDog/garigae
    rev: v0.2.0
    hooks:
      - id: garigae
```

## 비슷한 도구와 고르는 법

| 필요한 것 | 맞는 도구 |
|---|---|
| 붙여넣기 직전에 로그의 키와 한국형 개인정보 가리기, Claude Code 프롬프트 검사 | **garigae** |
| Git 저장소와 커밋 기록 전체에서 유출된 키 찾기 | [gitleaks](https://github.com/gitleaks/gitleaks), [TruffleHog](https://github.com/trufflesecurity/trufflehog) |
| 내 LLM 앱의 입력과 스트리밍 응답을 코드에서 가리기 (Python 라이브러리) | [garim](https://pypi.org/project/garim/) |
| 단서가 없는 이름처럼 문맥으로 판단해야 하는 개인정보 | [Microsoft Presidio](https://github.com/microsoft/presidio) |

garigae는 규칙(정규식과 검증)으로만 찾는 작은 도구입니다. 저장소 전체 검사나 문맥 기반 탐지를 대신하지 않으니 함께 쓰세요.

## 한계

**모든 민감정보를 찾아내지는 못합니다.** 붙여넣기 전에 결과를 직접 확인하세요.

- "이름:"이나 "과장님" 같은 단서가 없는 이름, 도로명이나 번지가 없는 주소, 하이픈이 없는 유선전화, 1588 같은 대표번호, 은행 이름이나 "계좌" 같은 말이 옆에 없는 계좌번호, 표에 없는 서비스의 키, `password=`처럼 이름이 붙지 않은 비밀번호, 앞에 "여권"이 없는 여권번호는 찾지 못합니다.
- 우연히 형식이 맞는 숫자나 이름처럼 보이는 말을 가릴 수 있습니다.
- 이미 유출된 키는 가려도 소용없습니다. 즉시 폐기하고 재발급하세요.

## 로드맵

앞으로 넣을 기능과 넣지 않기로 한 기능은 [ROADMAP.md](ROADMAP.md)에, 버전마다 달라진 것은 [CHANGELOG.md](CHANGELOG.md)에 있습니다.

## 믿을 수 있는지 확인하기

- [무엇을 보내고 무엇을 남기나](docs/data.md): 확장의 권한, 보내는 내용의 예시, 저장하는 것, 지우는 방법
- [잘못 찾는 비율과 속도](docs/measure.md): 재는 방법과 결과, 남은 한계
- [보안 문제 알리기](SECURITY.md)

## English

**garigae** ("가리개", Korean for *cover*) masks secrets and personal data in text before it leaves your machine.

- **Use it when** you paste logs or code into an AI chatbot, Slack or a GitHub issue, or when you want Claude Code to stop a prompt that contains a secret.
- **Detects** private keys, JWTs, GitHub tokens, AWS keys, API keys (OpenAI, Anthropic, Google, Slack, Hugging Face, Stripe, GitLab), passwords in connection URLs and in settings such as `DB_PASSWORD=...`, emails, card numbers (Luhn-checked), Korean resident registration numbers (date-checked), passport numbers next to a passport keyword, Korean driver's license numbers, business registration numbers (checksum-checked), bank account numbers next to a bank name or an account keyword, Korean phone numbers, Korean names and street addresses that come with a clue (a label, a title, a table header), and forbidden words you define.
- **Consistent placeholders**: the same value always becomes the same placeholder (`<EMAIL_1>`), so masked logs stay readable.
- **Stays in-house**: detection runs locally and originals are never stored. Only the browser extension, and only when a report address is set, sends partially masked values to your own report server. No dependencies beyond the Python standard library.
- **Configurable**: `garigae config --expose EMAIL` leaves a kind unmasked, `--word` adds a forbidden word; the CLI and the plugin share the setting.

```console
$ pip install git+https://github.com/MartinDog/garigae
$ cat error.log | garigae      # mask a file or a pipe
$ garigae --clip               # mask the clipboard in place
$ garigae --check src/*.py     # report locations only, exit 1 if anything is found
```

A browser extension for ChatGPT, Claude, Gemini and Copilot on the web is in [extension/](extension/README.md): it masks pasted text and blocks a send that still contains secrets. Each kind can be masked, asked about or blocked, and placeholders in the reply can be turned back into the original values on that page. It is not yet on the Chrome Web Store.

As a Claude Code plugin (`/plugin install garigae --marketplace MartinDog/garigae`), it checks every prompt you submit. A prompt with secrets is blocked before it reaches Claude, and the masked version is copied to your clipboard to paste and resend. Hooks cannot rewrite a prompt, so blocking is how it works. It checks prompts only, not files that Claude reads with its tools.

For teams, `garigae serve` runs a small report server and dashboard on one office PC (Python standard library and SQLite, no other setup). A browser setup wizard opens on first run to set the admin password, choose whether to accept reports from other PCs, and confirm that the extension is connected. Install scripts for Windows and macOS (`install/`) set it up to start at login, and each employee PC gets the extension from a join page served by the server, with the report address and account name already inside. The extension reports the account, site, kind and a partially masked value (`010-****-5678`) and the outcome (masked, kept as is or blocked) for each finding — never the prompt or the full value — and the dashboard shows counts by day, kind, account and site. An admin sets the policy (mask, ask, block or allow per kind, ask about or block attachments, plus company forbidden words) in the dashboard and the extensions pick it up. There are admin and viewer accounts, a tamper-evident access log, daily backups, and one-command HTTPS (`garigae https on`). It also produces a printable one-page monthly report and a draft employee notice and consent form (Korean).

The extension also reads attachments (xlsx, docx, pptx, hwpx, csv, plain text) inside the browser and can attach a masked copy. PDFs and images are not inspected.

It is rule-based and does not find names, addresses or bank account numbers without such context, or generic passwords. Review the output before you share it. For scanning a whole repository use gitleaks or TruffleHog.

## 개발

```console
$ python -m unittest discover tests                # 탐지 규칙, CLI, 훅, 관리 서버
$ node --test extension/test/rules.test.js
$ cd extension/test/e2e && npm install && npm test   # 실제 크로미움 (Playwright 필요)
$ claude plugin validate .
```

- 탐지 규칙은 `src/garigae/rules.py`와 `extension/rules.js`에 있고 같은 결과를 내야 합니다. 두 파일과 `tests/cases.json`을 함께 고칩니다.
- 체험 페이지(`docs/index.html`)는 확장의 `rules.js`와 `inspect.js`를 그대로 씁니다. 둘을 고쳤으면 `cp extension/rules.js extension/inspect.js docs/try/`를 실행하세요. 다르면 테스트가 실패합니다.
