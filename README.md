# garigae (가리개)

**로그나 코드를 AI에게 보내기 전에 API 키와 개인정보를 가려 주는 도구입니다.** 터미널 명령(CLI), Claude Code 플러그인, 브라우저 확장으로 쓸 수 있습니다.

> **garigae** masks secrets and Korean personal data (API keys, tokens, resident registration numbers, phone numbers, emails, card numbers) *before* you paste logs into ChatGPT, Claude, Slack or a GitHub issue. Zero-dependency Python CLI and Claude Code plugin. See [English](#english).

```console
$ cat error.log | garigae
user=<EMAIL_1> phone=<PHONE_1> key=<AWS_KEY_1>
다시 로그인: <EMAIL_1>
garigae: 4개를 가렸습니다 (EMAIL 2, PHONE 1, AWS_KEY 1)
```

## 이럴 때 씁니다

- 에러 로그를 ChatGPT, Claude, Gemini 같은 AI 챗봇에 붙여넣기 전에 API 키와 토큰을 지우고 싶을 때
- 주민등록번호, 전화번호, 이메일, 카드번호가 섞인 로그를 슬랙이나 GitHub 이슈에 올려야 할 때
- Claude Code에 입력하는 프롬프트에 민감정보가 섞이면 전송 전에 자동으로 막고 싶을 때
- 커밋이나 CI에서 키와 개인정보가 들어간 파일을 걸러내고 싶을 때

## 특징

- **흐름이 남는 가림**: 같은 값에는 같은 번호(`<EMAIL_1>`)가 붙어, 가린 뒤에도 로그를 읽고 분석할 수 있습니다.
- **한국형 개인정보**: 주민등록번호·외국인등록번호, 국내 휴대폰 번호, 카드번호를 찾습니다. 한글이 바로 붙어 있어도(`번호는010-1234-5678입니다`) 찾습니다.
- **오탐 줄이기**: 주민등록번호는 생년월일을, 카드번호는 Luhn 검증 숫자를 확인합니다.
- **내 컴퓨터 안에서만 동작**: 네트워크 통신이 없고, 원본을 저장하지 않으며, 외부 의존성이 없습니다(Python 표준 라이브러리만 사용).
- **종류별 설정**: 어떤 종류를 가리고 어떤 종류를 노출할지 정할 수 있습니다.

## 설치

**CLI** (Python 3.9 이상)

```console
$ pip install git+https://github.com/MartinDog/garigae
```

**Claude Code 플러그인** (Claude Code 안에서 입력, `python3` 필요)

```
/plugin install garigae --marketplace MartinDog/garigae
```

**브라우저 확장** (ChatGPT, Claude, Gemini, Copilot 웹)

[extension/README.md](extension/README.md)를 보세요. 아직 웹 스토어에 올리지 않아 개발자 모드로 불러와야 합니다.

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

플러그인을 켜 두면 프롬프트를 보낼 때마다 자동으로 검사합니다. 민감정보가 있으면 **Claude에게 보내지 않고**, 가린 버전을 클립보드에 넣어 줍니다. 붙여넣어 다시 보내면 됩니다.

```
UserPromptSubmit operation blocked by hook:
garigae: 민감정보 2개(EMAIL 1, AWS_KEY 1)가 있어 Claude에게 보내지 않았습니다.
가린 버전을 클립보드에 복사했습니다. 붙여넣어 다시 보내세요.

메일 <EMAIL_1> 로 로그인이 안 돼. key=<AWS_KEY_1>
```

Claude Code의 입력 훅은 프롬프트를 고쳐 쓸 수 없어서, 자동으로 바꿔 보내지 않고 이렇게 한 번 막는 방식으로 동작합니다.

| 명령 | 하는 일 |
|---|---|
| `/garigae:settings 이메일은 노출해줘` | 가릴 종류와 노출할 종류를 확인하고 변경 |
| `/garigae:mask error.log` | 파일을 가린 버전으로만 읽도록 Claude에게 지시 ("이 로그 가려서 읽어줘"라고 말해도 됩니다) |

알아둘 점:

- 클립보드를 쓸 수 없는 환경(SSH 등)에서는 가린 버전을 화면에 보여 주고, 길면 임시 파일로 저장해 경로를 알려 줍니다.
- 검사에 실패하면(예: `python3` 없음) 프롬프트를 통과시키지 않고 막습니다.
- **프롬프트 입력만 검사합니다.** Claude가 도구로 직접 읽는 파일이나 명령 출력은 가리지 않습니다. 그런 파일은 `/garigae:mask`로 읽게 하세요.
- 막힌 프롬프트는 Claude에게 전달되지 않지만, 내 컴퓨터의 Claude Code 입력 기록 파일에는 남을 수 있습니다.
- 백그라운드 에이전트의 보고나 예약 작업의 프롬프트에도 같은 검사가 적용됩니다.
- Linux의 Claude Code 2.1.358에서 확인했습니다. macOS와 Windows는 아직 확인하지 못했습니다.

## 브라우저 확장

ChatGPT 같은 웹 챗봇의 입력창에서 동작합니다. 붙여넣는 글은 가려서 붙여넣고, 직접 입력한 민감정보는 보내는 순간에 전송을 막고 그 자리에서 가립니다. 서버가 필요 없고, 회사는 브라우저 정책으로 설치와 설정을 강제할 수 있습니다. 설치, 관리자 설정, 한계는 [extension/README.md](extension/README.md)에 있습니다.

## 설정

기본값은 모든 종류를 가리는 것입니다. 설정은 CLI와 플러그인에 함께 적용됩니다.

```console
$ garigae config                       # 현재 설정 보기
$ garigae config --expose EMAIL,PHONE  # 가리지 않고 노출
$ garigae config --mask EMAIL          # 다시 가림
$ garigae config --reset               # 모두 가림 (기본값)
```

설정 파일은 `~/.config/garigae/config.json`입니다(Windows는 `%APPDATA%\garigae\config.json`). 직접 고쳐도 됩니다.

```json
{ "expose": ["EMAIL", "PHONE"] }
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
| `URL_PASSWORD` | 접속 URL의 비밀번호 | `postgres://app:비밀번호@db/x` |
| `EMAIL` | 이메일 | `kim@example.com` |
| `RRN` | 주민등록번호·외국인등록번호 | `900101-1234567` |
| `CARD` | 카드번호 | `4111 1111 1111 1111` |
| `PHONE` | 국내 휴대폰 번호 | `010-1234-5678`, `+82 10-1234-5678` |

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
| 이름, 주소처럼 문맥으로 판단해야 하는 개인정보 | [Microsoft Presidio](https://github.com/microsoft/presidio) |

garigae는 규칙(정규식과 검증)으로만 찾는 작은 도구입니다. 저장소 전체 검사나 문맥 기반 탐지를 대신하지 않으니 함께 쓰세요.

## 한계

**모든 민감정보를 찾아내지는 못합니다.** 붙여넣기 전에 결과를 직접 확인하세요.

- 이름, 주소, 계좌번호, 유선전화, 표에 없는 서비스의 키, `password=...` 같은 일반 비밀번호는 찾지 못합니다.
- 우연히 형식이 맞는 숫자를 가릴 수 있습니다.
- 이미 유출된 키는 가려도 소용없습니다. 즉시 폐기하고 재발급하세요.

## English

**garigae** ("가리개", Korean for *cover*) masks secrets and personal data in text before it leaves your machine.

- **Use it when** you paste logs or code into an AI chatbot, Slack or a GitHub issue, or when you want Claude Code to stop a prompt that contains a secret.
- **Detects** private keys, JWTs, GitHub tokens, AWS keys, passwords in connection URLs, emails, card numbers (Luhn-checked), Korean resident registration numbers (date-checked) and Korean mobile numbers.
- **Consistent placeholders**: the same value always becomes the same placeholder (`<EMAIL_1>`), so masked logs stay readable.
- **Local only**: no network calls, no dependencies beyond the Python standard library, originals are never stored.
- **Configurable**: `garigae config --expose EMAIL` leaves a kind unmasked; the CLI and the plugin share the setting.

```console
$ pip install git+https://github.com/MartinDog/garigae
$ cat error.log | garigae      # mask a file or a pipe
$ garigae --clip               # mask the clipboard in place
$ garigae --check src/*.py     # report locations only, exit 1 if anything is found
```

A browser extension for ChatGPT, Claude, Gemini and Copilot on the web is in [extension/](extension/README.md): it masks pasted text and blocks a send that still contains secrets. It is not yet on the Chrome Web Store.

As a Claude Code plugin (`/plugin install garigae --marketplace MartinDog/garigae`), it checks every prompt you submit. A prompt with secrets is blocked before it reaches Claude, and the masked version is copied to your clipboard to paste and resend. Hooks cannot rewrite a prompt, so blocking is how it works. It checks prompts only, not files that Claude reads with its tools.

It is rule-based and does not find names, addresses, bank account numbers or generic passwords. Review the output before you share it. For scanning a whole repository use gitleaks or TruffleHog.

## 개발

```console
$ python -m unittest discover tests
$ node --test extension/test/rules.test.js
$ claude plugin validate .
```

## 라이선스

[Apache License 2.0](LICENSE)
