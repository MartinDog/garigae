#!/bin/bash
# garigae 관리 서버 설치 마법사 (macOS)
#
# 하는 일: Python 확인 -> garigae 설치 -> 서버 시작(자동 실행 등록)
# 끝나면 브라우저에 설정 마법사가 열린다. 다시 실행하면 최신판으로 바꾼다.
#
#   curl -fsSL https://raw.githubusercontent.com/MartinDog/garigae/main/install/server-install.sh | bash
set -u

PORT="${GARIGAE_PORT:-8787}"
SOURCE="${GARIGAE_SOURCE:-https://github.com/MartinDog/garigae/archive/refs/heads/main.zip}"
ROOT="${GARIGAE_HOME:-$HOME/.garigae}"
VENV="$ROOT/venv"

step() { printf '\n\033[36m[%s/3] %s\033[0m\n' "$1" "$2"; }
fail() { printf '\033[31m%s\033[0m\n' "$1" >&2; exit 1; }

ask() {
  [ "${GARIGAE_YES:-}" = "1" ] && return 0
  local answer=""
  # curl | bash 로 실행하면 표준 입력이 이 스크립트라서, 터미널에서 직접 읽는다.
  read -r -p "$1 [Y/n] " answer < /dev/tty 2>/dev/null || return 0
  case "$answer" in "" | y* | Y* | 예*) return 0 ;; *) return 1 ;; esac
}

good_python() {
  "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' > /dev/null 2>&1
}

find_python() {
  local candidate
  for candidate in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if command -v "$candidate" > /dev/null 2>&1 && good_python "$candidate"; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

echo "garigae 관리 서버 설치 마법사"
echo "브라우저 확장이 가린 내역을 이 PC에 모아 현황판으로 보여 주는 서버를 설치합니다."

step 1 "Python 확인"
PYTHON="$(find_python)" || fail "Python 3.9 이상이 필요합니다.
'명령어 라인 개발자 도구' 설치 창이 떴으면 설치를 누르고, 끝난 뒤 이 명령을 다시 실행하세요.
창이 뜨지 않았으면 터미널에서 xcode-select --install 을 실행하세요."
echo "$("$PYTHON" --version 2>&1) ($PYTHON)"

step 2 "garigae 설치"
mkdir -p "$ROOT" || fail "폴더를 만들지 못했습니다: $ROOT"
if [ ! -x "$VENV/bin/python" ]; then
  "$PYTHON" -m venv "$VENV" || fail "설치할 폴더를 준비하지 못했습니다: $VENV"
fi
"$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade "$SOURCE" \
  || fail "garigae를 설치하지 못했습니다. 인터넷 연결을 확인한 뒤 다시 실행하세요."
# HTTPS 인증서를 만들 때 쓴다. 없으면 macOS의 openssl을 쓰므로 실패해도 계속한다.
"$VENV/bin/python" -m pip install --quiet --disable-pip-version-check cryptography || true
echo "garigae $("$VENV/bin/python" -m garigae --version) 을(를) $ROOT 에 설치했습니다."

step 3 "서버 시작"
echo "다른 PC의 보고를 받을 때 macOS가 '들어오는 연결을 허용할까요?'라고 물으면 허용을 누르세요."
if ask "PC를 켤 때마다 자동으로 실행할까요?"; then
  "$VENV/bin/python" -m garigae autostart on --port "$PORT"
  code=$?
  # 2는 이 운영체제에서 자동 실행을 등록할 수 없다는 뜻이다. 그때는 아래에서 직접 실행한다.
  if [ "$code" -eq 0 ]; then
    echo
    echo "설치를 마쳤습니다. 명령은 $VENV/bin/garigae 입니다."
    exit 0
  fi
  [ "$code" -eq 2 ] || exit "$code"
fi
echo "이 창을 닫으면 서버가 꺼집니다. 다시 켜려면: $VENV/bin/garigae serve"
exec "$VENV/bin/python" -m garigae serve --port "$PORT"
