# Claude Code 스킬 안내

[Claude Code](https://claude.com/claude-code)에 설치해 쓰는 garigae 플러그인입니다. 입력한 글에 키나 개인정보가 있으면 **Claude에게 보내기 전에 막고**, 로그 같은 파일은 가린 내용만 읽게 합니다. 검사는 모두 내 컴퓨터에서 합니다.

웹에서 ChatGPT나 Claude를 쓴다면 [브라우저 확장](../README.md#혼자-쓰기)이 맞습니다.

## 설치

Claude Code 안에서 입력합니다. `python3`(3.9 이상)이 필요하고, 그 밖에 설치할 것은 없습니다.

```
/plugin install garigae --marketplace MartinDog/garigae
```

## 구성

| | 언제 | 하는 일 |
|---|---|---|
| 자동 검사 (훅) | 프롬프트를 보낼 때마다 자동으로 | 민감정보가 있으면 막고, 가린 글을 클립보드에 넣습니다. |
| `/garigae:mask` | 파일을 읽힐 때 | 파일을 가린 내용으로만 읽게 합니다. |
| `/garigae:settings` | 가릴 종류를 바꿀 때 | 종류마다 가릴지 그대로 둘지 정합니다. |

## 자동 검사

설치하면 바로 동작합니다. 민감정보가 있으면 이렇게 나옵니다.

```
UserPromptSubmit operation blocked by hook:
garigae: 민감정보 2개(EMAIL 1, AWS_KEY 1)가 있어 Claude에게 보내지 않았습니다.
가린 버전을 클립보드에 복사했습니다. 붙여넣어 다시 보내세요.

메일 <EMAIL_1> 로 로그인이 안 돼. key=<AWS_KEY_1>
```

붙여넣어 다시 보내면 됩니다. 브라우저 확장처럼 바꿔서 이어 보내지 않는 까닭은, Claude Code의 입력 훅이 프롬프트를 고쳐 쓸 수 없기 때문입니다.

## `/garigae:mask` 파일을 가려서 읽기

```
/garigae:mask error.log
```

"이 로그 가려서 읽어줘"라고 말해도 됩니다. Claude는 원본 대신 아래처럼 가린 내용을 읽습니다. 원본 파일은 바뀌지 않습니다.

```
user=<EMAIL_1> phone=<PHONE_1> key=<AWS_KEY_1>
다시 로그인: <EMAIL_1>
```

같은 값에는 같은 번호가 붙어, 가린 뒤에도 흐름을 따라 분석할 수 있습니다.

## `/garigae:settings` 가릴 종류 정하기

```
/garigae:settings                    # 지금 설정 보기
/garigae:settings 이메일은 노출해줘
/garigae:settings 전부 다시 가려줘
```

기본값은 모든 종류를 가리는 것입니다. 다음 프롬프트부터 적용되고, 터미널의 `garigae` 명령에도 함께 적용됩니다. 어떤 종류가 있는지는 [탐지 항목](../ReadMeForDev.md#탐지-항목)에 있습니다.

프로젝트 이름 같은 **금칙어**는 채팅에 적지 말고 터미널에서 넣으세요. 채팅에 적으면 그 말이 Claude에게 전달됩니다. [CLI를 설치](../ReadMeForDev.md#설치)해야 합니다.

```console
$ garigae config --word "프로젝트 가온"
```

## 회사 서버에 연결하기

회사에서 가리개 관리 서버를 쓴다면, 관리자에게 받은 명령을 내 터미널에서 한 번 실행합니다. 그 뒤로는 자동 검사가 회사 정책을 따릅니다. [CLI를 설치](../ReadMeForDev.md#설치)해야 합니다.

```console
$ garigae link "관리자가 알려 준 설치 주소" --name 내이름 --fingerprint 지문
$ garigae link          # 지금 상태 보기
$ garigae link --off    # 연결 끊기
```

- 설치 주소는 채팅에 적지 마세요. 채팅에 적으면 Claude에게 전달됩니다.
- 회사가 "막기"로 정한 종류나, 개인정보가 한 번에 너무 많이 든 글은 이유를 알려 주고 보내지 않습니다. 이때는 가린 글도 주지 않으니 지우거나 줄여서 다시 보내세요.
- 회사 정책이 `/garigae:settings`의 설정보다 먼저입니다.
- 서버에는 이름과 플러그인의 버전을 보냅니다. 관리자가 보고를 켰으면 찾은 종류와 처리 결과도 보내며, 값과 프롬프트는 보내지 않습니다. `garigae link`가 보고하는지 알려 줍니다.

자세한 것은 [개발자 안내](../ReadMeForDev.md#claude-code를-회사-서버에-연결하기)에 있습니다.

## 알아 두세요

- **프롬프트 입력만 자동으로 검사합니다.** Claude가 도구로 직접 읽는 파일이나 명령 출력은 가리지 않습니다. 그런 파일은 `/garigae:mask`로 읽게 하세요.
- `/garigae:mask`는 Claude에게 주는 지시입니다. Claude가 원본을 여는 것을 강제로 막지는 못합니다.
- 검사에 실패하면(예: `python3` 없음) 프롬프트를 보내지 않고 막습니다.
- 클립보드를 쓸 수 없는 환경(SSH 등)에서는 가린 글을 화면에 보여 주고, 길면 임시 파일로 저장해 경로를 알려 줍니다.
- 막힌 프롬프트는 Claude에게 전달되지 않지만, 내 컴퓨터의 Claude Code 입력 기록 파일에는 남을 수 있습니다.
- 백그라운드 에이전트의 보고나 예약 작업의 프롬프트에도 같은 검사가 적용됩니다.
- 모든 민감정보를 찾지는 못합니다. 단서가 없는 이름이나 `password=...` 같은 일반 비밀번호는 놓칩니다. 자세한 것은 [한계](../ReadMeForDev.md#한계)를 보세요.
- Linux의 Claude Code 2.1.358에서 확인했습니다. macOS와 Windows는 아직 확인하지 못했습니다.

## English

A Claude Code plugin that keeps secrets and Korean personal data out of your prompts. A `UserPromptSubmit` hook blocks prompts containing API keys, tokens, private keys, resident registration numbers, phone numbers, emails, card or bank account numbers, and puts a masked copy on your clipboard. `/garigae:mask <file>` tells Claude to read files in masked form only, and `/garigae:settings` chooses which kinds to mask. Everything runs locally with Python 3.9+ and no dependencies.

```
/plugin install garigae --marketplace MartinDog/garigae
```
