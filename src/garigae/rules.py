"""탐지 규칙. 겹치는 구간은 목록에서 앞에 있는 규칙이 이긴다.

한글은 정규식의 \\w, \\b에서 단어 문자로 취급된다. "번호는010-..."처럼 한글이
바로 붙은 값을 놓치지 않도록 경계는 모두 ASCII 문자 집합으로 직접 적는다.
"""

import re
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable, Iterator, Optional, Pattern, Tuple


def _digits(value: str) -> str:
    return re.sub(r"[^0-9]", "", value)


def _phone_key(value: str) -> str:
    """+82 10-... 과 010-... 을 같은 번호로 본다."""
    return re.sub(r"^820?", "0", _digits(value))


def _valid_rrn(value: str) -> bool:
    """생년월일만 검사한다. 2020년 10월 이후 발급된 번호에는 검증 숫자가 없다."""
    d = _digits(value)
    century = 1900 if d[6] in "1256" else 2000
    try:
        born = date(century + int(d[:2]), int(d[2:4]), int(d[4:6]))
    except ValueError:
        return False
    return born <= date.today()


def _valid_card(value: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(_digits(value))):
        n = int(ch) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _valid_brn(value: str) -> bool:
    """사업자등록번호의 검증 숫자."""
    d = [int(ch) for ch in _digits(value)]
    total = sum(n * w for n, w in zip(d, (1, 3, 7, 1, 3, 7, 1, 3, 5))) + d[8] * 5 // 10
    return (10 - total % 10) % 10 == d[9]


def _valid_account(value: str) -> bool:
    """계좌번호에는 은행 공통의 검증 숫자가 없다. 길이만 보고, 전화번호는 뺀다."""
    if re.fullmatch(r"0[0-9]{1,2}-[0-9]{3,4}-[0-9]{4}", value):
        return False  # "부산 051-123-4567"
    d = _digits(value)
    return 10 <= len(d) <= 14 and not re.fullmatch(r"01[016789][0-9]{7,8}", d)


_ASCII = re.compile(r"[\x21-\x7e]+")
_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+")


def _secret_like(value: str) -> bool:
    """설정이나 코드의 "password=" 뒤에 온 것이 실제 값처럼 보이는지. 코드의 식이나 변수 이름은 뺀다."""
    if not _ASCII.fullmatch(value) or re.search(r"[()\[\]{}<>]", value) or value[0] in "$%":
        return False
    if _DOTTED.fullmatch(value):
        return False  # os.environ, config.password
    if value[0] in "/~." or ":/" in value:
        return False  # 경로와 주소
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", value):
        return False  # 코드의 16진수
    # 글자, 숫자, 기호 가운데 둘 이상이 섞여 있어야 한다. my-app-secret 같은 이름은 글자뿐인 것으로 본다.
    kinds = sum(1 for kind in (r"[A-Za-z]", r"[0-9]", r"[^A-Za-z0-9_.-]") if re.search(kind, value))
    return kinds >= 2


def _valid_password(value: str) -> bool:
    # 비밀번호는 숫자만으로 된 것도 흔하다.
    return _secret_like(value) or bool(re.fullmatch(r"[0-9]{6,}", value))


_EXAMPLE = re.compile(r"pass|password|passwd|pwd|<[^<>]+>|\$?\{.+\}|\$[A-Za-z_][A-Za-z0-9_]*|%[sd]", re.IGNORECASE)


def _valid_url_password(value: str) -> bool:
    # 문서와 코드의 예시는 비밀번호가 아니다. user:pass@host, <password>, ${DB_PASSWORD}, %s
    return not _EXAMPLE.fullmatch(value)


def _valid_api_key(value: str) -> bool:
    return bool(re.search(r"[0-9]", value) and re.search(r"[A-Za-z]", value))


_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def _key_like(value: str) -> bool:
    """ "API 키:" 같은 말 뒤에 온 것이 실제 키처럼 보이는지. 글자와 숫자가 섞인 긴 덩어리가 있어야 한다.

    expires_in_3600, user_session_token_v2 같은 이름과 파일 이름은 덩어리마다 글자뿐이거나 숫자뿐이어서 빠진다.
    """
    if _UUID.fullmatch(value):
        return True
    return any(len(part) >= 12 and _valid_api_key(part) for part in re.split(r"[_.+/=%-]+", value))


# 계좌번호는 앞뒤에 은행 이름이나 "계좌" 같은 말이 있을 때만 찾는다.
_BANKS = (
    "국민|신한|우리|하나|농협|기업|수협|제일|씨티|산업|부산|대구|광주|전북|경남|제주|신협|"
    "우체국|새마을금고|카카오뱅크|카카오|토스뱅크|토스|케이뱅크|아이엠뱅크|KB|NH|IBK|SC|KDB|MG"
)
_ACCOUNT_NUMBER = r"[0-9]{2,6}(?:-[0-9]{1,8}){1,4}"


# 이름처럼 보이지만 이름이 아닌 말. 앞의 것은 이 말로 시작하면, 뒤의 것은 똑같으면 뺀다.
_NOT_NAME_START = tuple("이처 이러 이것 이곳 이들 전화 문의 주문 고객 신청 연락 이번 이름 이메 주소 주민 주식 주임 안내 안전 서비 서버 서울 이전 이후 전체 전산 전국 전자 전달 전송 구매 구분 구글 지점 지역 지금 지원 홍보 우리 한국 한글 한번 강사 조회 조직 조합 공장 공사 공지 방문 방법 성명 성별 성함 오늘 오전 오후 오류 임시 임대 임차 임직 정산 정책 하나 하루 원본 원장 천안 현재 현장 현황 진행 진료 차량 차장 배송 배달 남자 여자 여성 여러 여기 민원 송금 송장 양식 문자 권한 황금 추가 추천 변경 변호 함께 신입 신분 신한 윤리 서류 유효 유무".split())
_NOT_NAME = frozenset("이사 이상 이하 이용 이용자 이용료 이용권 이유 이미 이제 이런 이쪽 정보 정보는 정보를 정보가 유지 유선 유선상 임원 장소 장비 정규직 문서 문서는 문서를 고정 고유 신규 서명 전문가 전무 최고 최대 최소 최대한 최종 최종본 최근 남성 노동자 지정 미정 전부 모두 원래 주말 주간 장난아 진짜아 정말아 전혀아 이건아 추기경 주인공 주인장 조부모 조물주 원작자 주지사".split())
# "홍감독님", "김사장님"은 성에 직함을 붙인 말이다.
_NOT_NAME_END = tuple("감독 배우 작가 피디 선생 교수 박사 목사 검사 형사 사장 병장 실장 여사 장군".split())
_NOT_CITY = tuple(word + " " for word in "다시 즉시 혹시 역시 잠시 동시 표시 임시 일시 정시 당시 반드시 무시 제시 공시 요구 연구 친구 누구 가구 기구 도구 입구 출구 청구 복구 욕구 야구 축구 농구".split())

# 표에서 이름과 주소가 들어 있는 칸의 제목
_NAME_HEADS = frozenset("이름 성명 성함 고객명 회원명 직원명 사원명 환자명 학생명 담당자 담당자명 대표자 대표자명 예금주 수취인 수령인 신청인 신청자 계약자 작성자 받는분 받는사람 보내는분 보내는사람 고객이름 회원이름 직원이름".split())
_ADDRESS_HEADS = frozenset("주소 자택주소 집주소 배송지 배송주소 배송지주소 거주지 소재지 사업장주소 회사주소 도로명주소 지번주소 address".split())
_PASSPORT_HEADS = frozenset("여권번호 여권 passport passportno passportnumber".split())
_PASSPORT_CELL = re.compile(r"[A-Za-z][0-9]{8}|[A-Za-z][0-9]{3}[A-Za-z][0-9]{4}")
_NAME_CELL = re.compile(r"[가-힣]{2,5}|[가-힣] [가-힣]{1,3}|[A-Za-z][A-Za-z.'-]*(?: [A-Za-z.'-]+){1,3}")


def _valid_name(value: str) -> bool:
    # "구매팀 과장", "이번달 고객"의 앞부분은 이름이 아니다.
    return not (value in _NOT_NAME or value.startswith(_NOT_NAME_START) or value.endswith(_NOT_NAME_END)
                or value[-1] in "팀점들달팅님부급별의는를에적날")


def _valid_address(value: str) -> bool:
    return not value.startswith(_NOT_CITY)  # "다시 위로 3"


def _address_key(value: str) -> str:
    return re.sub(r"[ ,]", "", value)


def _cells(line: str, mark: str) -> list:
    """표의 한 줄을 칸으로 나눈다. [(시작, 끝)]. 쉼표로 나눈 줄에서는 따옴표 안의 쉼표를 칸의 일부로 본다."""
    cells, start, quoted = [], 0, False
    for i, ch in enumerate(line):
        if ch == '"' and mark == ",":
            quoted = not quoted
        elif ch == mark and not quoted:
            cells.append((start, i))
            start = i + 1
    cells.append((start, len(line)))
    return cells


def table_values(text: str) -> Iterator[Tuple[str, int, int]]:
    """엑셀에서 복사한 표나 CSV에서 제목이 이름이나 주소인 칸의 값을 찾는다. (종류, 시작, 끝)"""
    heads: dict = {}
    mark, width, at = "", 0, 0
    for line in text.split("\n"):
        begin, at = at, at + len(line) + 1
        if len(line) > 10000:
            heads = {}
            continue
        cells = _cells(line, mark) if heads else []
        if heads and len(cells) == width:
            for i, label in heads.items():
                a, b = cells[i]
                value = line[a:b].strip(' "\r')
                a += line[a:b].find(value)
                if label == "NAME":
                    fits = _NAME_CELL.fullmatch(value)
                elif label == "PASSPORT":
                    fits = _PASSPORT_CELL.fullmatch(value)
                else:
                    fits = len(value) >= 5 and not value.startswith("<")
                if fits:
                    yield label, begin + a, begin + a + len(value)
            continue
        heads = {}
        for sign in "\t|,":
            if sign not in line:
                continue
            cells = _cells(line, sign)
            titles = [line[a:b].strip(' "\r').replace(" ", "").lower() for a, b in cells]
            if sign == "," and (line[:1] in " \t" or any("=" in t for t in titles)):
                continue  # 들여 쓴 줄이나 "address, key = row"는 CSV의 제목이 아니라 코드다.
            heads = {i: "NAME" if t in _NAME_HEADS else "ADDRESS" if t in _ADDRESS_HEADS else "PASSPORT"
                     for i, t in enumerate(titles)
                     if t in _NAME_HEADS or t in _ADDRESS_HEADS or t in _PASSPORT_HEADS}
            if heads:
                mark, width = sign, len(cells)
                break


@dataclass(frozen=True)
class Rule:
    label: str
    pattern: Pattern
    # "value" 그룹이 있으면 그 부분만 가린다.
    valid: Callable[[str], bool] = lambda value: True
    # 표기가 달라도 같은 값이면 같은 번호를 붙이기 위한 정규화
    key: Callable[[str], str] = lambda value: value


RULES = [
    # END가 없으면(잘린 로그) 안전하게 끝까지 가린다.
    Rule(
        "PRIVATE_KEY",
        re.compile(
            # 표시 바로 뒤가 따옴표이면 키가 아니라 표시만 적은 코드다.
            r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?=\s|\\|\Z).*?"
            r"(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|\Z)",
            re.DOTALL,
        ),
    ),
    Rule(
        "JWT",
        re.compile(
            r"(?<![A-Za-z0-9])eyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*"
        ),
    ),
    Rule(
        "GITHUB_TOKEN",
        re.compile(r"gh[pousr]_[A-Za-z0-9_]{36,}|github_pat_[A-Za-z0-9_]{50,}"),
    ),
    Rule(
        "AWS_KEY",
        re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])"),
    ),
    Rule(
        "AWS_SECRET",
        re.compile(
            r"secret_?access_?key[\"']?\s*[:=]\s*[\"']?"
            r"(?P<value>[A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])",
            re.IGNORECASE,
        ),
    ),
    # OpenAI·Anthropic(sk-), Google(AIza), Slack(xox), Hugging Face(hf_), Stripe, GitLab
    Rule(
        "API_KEY",
        re.compile(
            r"(?<![A-Za-z0-9_-])(?:sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}"
            r"|hf_[A-Za-z0-9]{30,}|[sr]k_(?:live|test)_[0-9A-Za-z]{20,}|glpat-[A-Za-z0-9_-]{20,})(?![A-Za-z0-9_-])"
        ),
        valid=_valid_api_key,
    ),
    # Groq, Perplexity, xAI, NVIDIA, Tavily, Replicate, npm, Figma, Notion, Linear, Docker, Shopify, DigitalOcean,
    # Google OAuth, SendGrid, PyPI, Postman, 텔레그램 봇. 길이는 넉넉히 잡고 글자와 숫자가 섞인 것만 본다.
    Rule(
        "API_KEY",
        re.compile(
            r"(?<![A-Za-z0-9_-])(?:(?:gsk_|pplx-|xai-|nvapi-|tvly-|r8_|npm_|figd_|ntn_|lin_api_|dckr_pat_|shpat_|dop_v1_"
            r"|ya29\.|GOCSPX-)[A-Za-z0-9_-]{24,}|SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{30,}|pypi-AgEI[A-Za-z0-9_-]{50,}"
            r"|PMAK-[a-f0-9]{24}-[a-f0-9]{34}|[0-9]{8,10}:AA[A-Za-z0-9_-]{33})(?![A-Za-z0-9_-])"
        ),
        valid=_valid_api_key,
    ),
    # HTTP 헤더의 인증 토큰
    Rule(
        "API_KEY",
        re.compile(
            r"authorization[\"']?[ \t]{0,3}[:=][ \t]{0,3}[\"']?(?:bearer|basic|token)[ \t]{1,3}"
            r"(?P<value>[A-Za-z0-9._~+/=-]{8,512})",
            re.IGNORECASE,
        ),
    ),
    # 문장으로 적은 키. "API 키: ...", "토큰은 ...", "인증키 ...", "Client Secret: ..."
    Rule(
        "API_KEY",
        re.compile(
            r"(?:api[ _-]?(?:key|키)|(?:secret|시크릿|비밀|인증|서비스|service|access|액세스|엑세스)[ _-]?(?:key|키)"
            r"|client[ _-]?secret|클라이언트[ ]?시크릿|token|토큰)"
            r"(?:[은는이가을를도]|[ \t]?값[은는이]?)?[ \t]{0,3}[:=]?[ \t]{0,3}[\"'`]?"
            r"(?P<value>[A-Za-z0-9][A-Za-z0-9_.+/=%-]{14,254}[A-Za-z0-9=])(?![A-Za-z0-9_+/=%(\[{<$@:\\-])",
            re.IGNORECASE,
        ),
        valid=_key_like,
    ),
    Rule(
        "URL_PASSWORD",
        re.compile(
            r"[a-z][a-z0-9+.-]{1,20}://[^\s:/@]{0,256}:(?P<value>[^\s/]{1,512})@",
            re.IGNORECASE,
        ),
        valid=_valid_url_password,
    ),
    # DB_PASSWORD=..., "password": "...", 비밀번호: ...
    Rule(
        "PASSWORD",
        re.compile(
            r"(?:password|passwd|passphrase|pwd|비밀번호|암호)(?:[_-][A-Za-z0-9_-]{0,20}|[0-9]{0,3})[\"']?"
            r"[ \t]{0,3}[:=][ \t]{0,3}[\"']?(?P<value>[^\s\"',;]{6,128})",
            re.IGNORECASE,
        ),
        valid=_valid_password,
    ),
    # API_KEY=..., client_secret: ..., token = ...
    Rule(
        "PASSWORD",
        re.compile(
            r"(?:secret|token|api[_-]?key|access[_-]?key)(?:[_-][A-Za-z0-9_-]{0,20}|[0-9]{0,3})[\"']?"
            r"[ \t]{0,3}[:=][ \t]{0,3}[\"']?(?P<value>[^\s\"',;]{8,128})",
            re.IGNORECASE,
        ),
        valid=_secret_like,
    ),
    Rule(
        "EMAIL",
        re.compile(
            r"[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}"
        ),
        # git@github.com:owner/repo 는 이메일이 아니라 SSH 주소다.
        valid=lambda value: not value.startswith("git@"),
        key=str.lower,
    ),
    Rule(
        "RRN",
        re.compile(r"(?<![0-9])(?<![0-9]\.)[0-9]{6}[- ]?[1-8][0-9]{6}(?![0-9]|\.[0-9])"),  # 소수의 일부는 뺀다.
        valid=_valid_rrn,
        key=_digits,
    ),
    # 영문 한 글자와 숫자는 상품 번호에도 흔하다. 앞에 "여권"이 있을 때만 찾는다.
    Rule(
        "PASSPORT",
        re.compile(
            r"(?:여권|passport)(?:[ \t]{0,2}(?:번호|number|no\.?))?[ \t]{0,2}[:：=#-]?[ \t]{0,2}"
            r"(?P<value>[A-Za-z][0-9]{8}|[A-Za-z][0-9]{3}[A-Za-z][0-9]{4})(?![0-9A-Za-z])",
            re.IGNORECASE,
        ),
        key=str.upper,
    ),
    Rule(
        "CARD",
        re.compile(
            r"(?<![0-9A-Za-z])(?<![0-9]\.)(?:"
            r"[2-69][0-9]{3}([ -]?)[0-9]{4}\1[0-9]{4}\1[0-9]{4}"
            r"|3[47][0-9]{2}([ -]?)[0-9]{6}\2[0-9]{5}"
            r")(?![0-9A-Za-z]|\.[0-9])"
        ),
        valid=_valid_card,
        key=_digits,
    ),
    Rule(
        "BRN",
        # 하이픈이 없으면 흔한 10자리 숫자와 구별되지 않아, 앞에 "사업자"가 있을 때만 찾는다.
        re.compile(
            r"(?:(?<![0-9A-Za-z-])(?=[0-9]{3}-[0-9]{2}-[0-9]{5}(?![0-9A-Za-z]|-[0-9]))"
            r"|사업자[^0-9\n]{0,12}(?=[0-9]{10}(?![0-9A-Za-z]|-[0-9])))"
            r"(?P<value>[0-9]{3}-?[0-9]{2}-?[0-9]{5})"
        ),
        valid=_valid_brn,
        key=_digits,
    ),
    Rule(
        "ACCOUNT",
        re.compile(
            r"(?:(?:계좌|입금|송금|이체|은행|뱅크|(?<![A-Za-z])(?i:account))[^0-9\n]{0,12}"
            r"(?P<value>" + _ACCOUNT_NUMBER + r"|[0-9]{10,14})"
            r"(?![0-9A-Za-z]|-[0-9]))"
        ),
        valid=_valid_account,
        key=_digits,
    ),
    # "국민 123456-04-123456"처럼 은행 이름만 바로 붙은 경우. "우리", "하나"는 흔한 말이라 하이픈이 있어야 한다.
    Rule(
        "ACCOUNT",
        re.compile(
            r"(?<![A-Za-z])(?:" + _BANKS + r")[ :)]{0,3}(?P<value>" + _ACCOUNT_NUMBER + r")"
            r"(?![0-9A-Za-z]|-[0-9])"
        ),
        valid=_valid_account,
        key=_digits,
    ),
    # "123456-04-123456 국민은행"처럼 뒤에 붙은 경우.
    Rule(
        "ACCOUNT",
        re.compile(
            r"(?<![0-9A-Za-z-])" + _ACCOUNT_NUMBER + r"(?=[ (]{0,3}(?:" + _BANKS + r"))"
        ),
        valid=_valid_account,
        key=_digits,
    ),
    # 운전면허번호: 지역-연도-일련번호-확인번호
    Rule(
        "DRIVER",
        re.compile(r"(?<![0-9A-Za-z-])(?:1[1-9]|2[0-8])-[0-9]{2}-[0-9]{6}-[0-9]{2}(?![0-9A-Za-z]|-[0-9])"),
        key=_digits,
    ),
    # 하이픈이 없으면 앞에 "면허"가 있을 때만 찾는다.
    Rule(
        "DRIVER",
        re.compile(
            r"면허[^0-9\n]{0,12}(?P<value>(?:1[1-9]|2[0-8])-?[0-9]{2}-?[0-9]{6}-?[0-9]{2})(?![0-9A-Za-z]|-[0-9])"
        ),
        key=_digits,
    ),
    Rule(
        "PHONE",
        re.compile(
            r"(?<![0-9A-Za-z])(?<![0-9]\.)(?:\+?82[- .]?(?:\(0\)|0)?|0)"
            r"1[016789][- .]?[0-9]{3,4}[- .]?[0-9]{4}(?![0-9A-Za-z])"
        ),
        key=_phone_key,
    ),
    # 유선전화는 지역번호 뒤에 하이픈이나 괄호가 있을 때만 찾는다.
    Rule("PHONE", re.compile(r"(?<![0-9A-Za-z-])\(?0(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|50[2-8]?)[-)][ ]?[0-9]{3,4}-[0-9]{4}(?![0-9A-Za-z]|-[0-9])"), key=_phone_key),
    # 이름에는 정해진 형식이 없다. 앞뒤에 이름이라는 단서가 있을 때만 찾는다.
    # "이름: 홍길동", "name": "홍길동"
    Rule("NAME", re.compile(r"""(?:이름|성명|성함|고객명|회원명|직원명|사원명|환자명|학생명|담당자명?|대표자명?|예금주|수취인|수령인|신청[인자]|계약자|작성자|받는 ?(?:분|사람)|보내는 ?(?:분|사람)|(?<![A-Za-z])[Nn][Aa][Mm][Ee])["'”’]?[ \t]*[:：=][ \t]*["'“‘]?(?P<value>(?:[김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추]|남궁|황보|제갈|사공|선우|독고)[가-힣]{1,2})(?=[^가-힣]|$|님|씨|입니다|이고|이며|이라|이에요|예요|은|는|이|가|을|를|의|과|와|에게|께|귀하|외)"""), valid=_valid_name),
    # "이름은 홍길동입니다"
    Rule("NAME", re.compile(r"""(?:이름|성명|성함)(?:은|는)[ \t]+(?P<value>(?:[김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추]|남궁|황보|제갈|사공|선우|독고)[가-힣]{2})(?=입니다|이고|이며|이에요|예요|이라|님|씨|[.,\n]|$)"""), valid=_valid_name),
    # "홍길동 과장님", "홍길동 씨"
    Rule("NAME", re.compile(r"""(?<![가-힣])(?P<value>(?:[김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추]|남궁|황보|제갈|사공|선우|독고)[가-힣]{2})(?=[ \t]?(?:님|씨)(?![가-힣]{2})|[ \t]{0,2}(?:대표|이사|상무|전무|부장|차장|과장|대리|사원|주임|팀장|실장|본부장|점장|원장|교수|선생|변호사|세무사|회계사|간호사|기사|매니저|고객|회원|환자|학생|어르신)(?:님|$|[^가-힣]|[은는이가을를의께]))"""), valid=_valid_name),
    # "홍길동 010-1234-5678"
    Rule("NAME", re.compile(r"""(?<![가-힣])(?P<value>(?:[김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추]|남궁|황보|제갈|사공|선우|독고)[가-힣]{2})(?=[ \t,:/(|]{1,3}(?:\+?82[- .]?(?:\(0\)|0)?|0)1[016789][- .]?[0-9]{3,4}[- .]?[0-9]{4}(?![0-9A-Za-z]))"""), valid=_valid_name),
    # 시·도나 시·군·구로 시작하고 도로명이나 동에 번지가 붙은 것. 뒤의 동·호수까지 가린다.
    Rule("ADDRESS", re.compile(r"""(?<![가-힣0-9])(?:(?:(?:서울(?:특별시|시)?|(?:부산|대구|인천|광주|대전|울산)(?:광역시|시)?|세종(?:특별자치시|시)?|경기도?|강원(?:특별자치도|도)?|충청[남북]도|충[남북]|전라[남북]도|전북(?:특별자치도)?|전남|경상[남북]도|경[남북]|제주(?:특별자치도|도)?)[ ]{1,2}(?:[가-힣]{1,4}[시군구][ ]{1,2}){0,2}|[가-힣]{1,4}[시군구][ ]{1,2}[가-힣]{1,4}[시군구][ ]{1,2})(?:[가-힣0-9]{1,6}[읍면][ ]{1,2})?(?:[가-힣0-9·]{1,12}(?:(?<!으)로|길)(?:[ ]?[0-9]{1,4}(?:번|[가-라])?길)?[ ]?[0-9]{1,5}(?:-[0-9]{1,5})?|(?:[가-힣0-9]{1,8}[동리]|[가-힣]{1,4}[0-9]가)[ ](?:산[ ]?)?[0-9]{1,5}(?:-[0-9]{1,5})?(?:번지)?)|[가-힣]{1,4}[시군구][ ]{1,2}(?:[가-힣0-9]{1,6}[읍면][ ]{1,2})?[가-힣0-9·]{1,12}(?:(?<!으)로|길)(?:[ ]?[0-9]{1,4}(?:번|[가-라])?길)?[ ]?[0-9]{1,5}(?:-[0-9]{1,5})?)(?![0-9]|[ ]?(?:개|명|회|시|분|월|일|원|년|배|차|건|주|위|단|등|점|초|억|만|천|%|번(?!지|길)))(?:,?[ ]?(?:\([가-힣0-9 ,]{1,30}\)|[가-힣A-Za-z0-9]{1,20}(?:아파트|빌딩|타워|빌라|오피스텔|맨션|상가|APT)|[0-9A-Za-z가-힣]{1,5}동(?![가-힣])|(?:지하[ ]?)?[BF]?[0-9]{1,4}(?:층|호|F))(?![0-9])){0,5}"""), valid=_valid_address, key=_address_key),
]

# 회사나 사용자가 정한 금칙어. 규칙이 아니라 설정에서 온다.
WORD = "WORD"
LABELS = list(dict.fromkeys(rule.label for rule in RULES)) + [WORD]

MIN_WORD, MAX_WORD, MAX_WORDS = 2, 50, 200

# 건수 정책이 세는 개인정보. 키와 비밀번호, 사업자등록번호, 금칙어는 사람의 정보가 아니어서 세지 않는다.
PERSONAL = ("EMAIL", "RRN", "PASSPORT", "CARD", "ACCOUNT", "DRIVER", "PHONE", "NAME", "ADDRESS")
# 조합 정책. 이름이 이 종류와 같은 줄(표의 같은 행)에 있으면 걸린다.
COMBOS = {
    "contact": ("PHONE", "EMAIL"),
    "account": ("ACCOUNT",),
    "id": ("RRN", "PASSPORT", "DRIVER"),
}
# 화면에 보여 줄 이름. 확장의 rules.js와 같다.
NAMES = {
    "PRIVATE_KEY": "개인키", "JWT": "JWT", "GITHUB_TOKEN": "GitHub 토큰", "AWS_KEY": "AWS 액세스 키 ID",
    "AWS_SECRET": "AWS 시크릿 액세스 키", "API_KEY": "API 키·인증 토큰", "URL_PASSWORD": "접속 URL의 비밀번호",
    "PASSWORD": "설정의 비밀번호·비밀값", "EMAIL": "이메일", "RRN": "주민등록번호·외국인등록번호",
    "PASSPORT": "여권번호", "CARD": "카드번호", "BRN": "사업자등록번호", "ACCOUNT": "계좌번호",
    "DRIVER": "운전면허번호", "PHONE": "전화번호", "NAME": "이름", "ADDRESS": "주소", "WORD": "금칙어",
}
# 조합 정책의 이름. 확장의 COMBO_NAMES와 같다.
COMBO_NAMES = {
    "contact": "이름과 연락처(전화번호, 이메일)",
    "account": "이름과 계좌번호",
    "id": "이름과 주민등록번호·여권번호·운전면허번호",
}
# 건수 정책의 범위. 0이면 쓰지 않는다. 1건에 막으면 "막기"와 다르지 않아 2건부터 받는다.
MIN_LIMIT, MAX_LIMIT = 2, 1000


def clean_words(words: Iterable[str]) -> list:
    """앞뒤 공백, 빈 말, 중복을 없앤다. 너무 짧거나 길거나 많으면 ValueError."""
    result = {}
    for word in words:
        if not isinstance(word, str):
            raise ValueError("금칙어는 글자여야 합니다.")
        word = word.strip()
        if not word:
            continue
        if not MIN_WORD <= len(word) <= MAX_WORD or not word.isprintable():
            raise ValueError(f"금칙어는 {MIN_WORD}자에서 {MAX_WORD}자 사이의 한 줄이어야 합니다.")
        result.setdefault(word.lower(), word)
    if len(result) > MAX_WORDS:
        raise ValueError(f"금칙어는 {MAX_WORDS}개까지 넣을 수 있습니다.")
    return list(result.values())


def word_pattern(words: Iterable[str]) -> Optional[Pattern]:
    """대소문자는 구별하지 않는다. 영문·숫자로 시작하거나 끝나는 말은 다른 낱말의 일부이면 찾지 않는다."""
    parts = []
    for word in sorted(words, key=len, reverse=True):
        before = r"(?<![0-9A-Za-z])" if re.match(r"[0-9A-Za-z]", word) else ""
        after = r"(?![0-9A-Za-z])" if re.search(r"[0-9A-Za-z]\Z", word) else ""
        parts.append(before + re.escape(word) + after)
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None
