// garigae 탐지 규칙의 자바스크립트판.
// src/garigae/rules.py, core.py와 같은 결과를 내야 한다. 두 구현은 tests/cases.json을 함께 통과한다.
(function (root) {
  "use strict";

  const digits = (value) => value.replace(/[^0-9]/g, "");
  // +82 10-... 과 010-... 을 같은 번호로 본다.
  const phoneKey = (value) => digits(value).replace(/^820?/, "0");

  // 생년월일만 검사한다. 2020년 10월 이후 발급된 번호에는 검증 숫자가 없다.
  function validRrn(value) {
    const d = digits(value);
    const year = ("1256".includes(d[6]) ? 1900 : 2000) + Number(d.slice(0, 2));
    const month = Number(d.slice(2, 4));
    const day = Number(d.slice(4, 6));
    const born = new Date(year, month - 1, day);
    return (
      born.getFullYear() === year &&
      born.getMonth() === month - 1 &&
      born.getDate() === day &&
      born <= new Date()
    );
  }

  function validCard(value) {
    let total = 0;
    [...digits(value)].reverse().forEach((ch, i) => {
      const n = Number(ch) * (1 + (i % 2));
      total += n > 9 ? n - 9 : n;
    });
    return total % 10 === 0;
  }

  // 사업자등록번호의 검증 숫자.
  function validBrn(value) {
    const d = [...digits(value)].map(Number);
    const total = [1, 3, 7, 1, 3, 7, 1, 3, 5].reduce((sum, w, i) => sum + w * d[i], 0) + Math.floor((d[8] * 5) / 10);
    return (10 - (total % 10)) % 10 === d[9];
  }

  // 계좌번호에는 은행 공통의 검증 숫자가 없다. 길이만 보고, 전화번호는 뺀다.
  function validAccount(value) {
    if (/^0[0-9]{1,2}-[0-9]{3,4}-[0-9]{4}$/.test(value)) return false; // "부산 051-123-4567"
    const d = digits(value);
    return d.length >= 10 && d.length <= 14 && !/^01[016789][0-9]{7,8}$/.test(d);
  }

  // 설정이나 코드의 "password=" 뒤에 온 것이 실제 값처럼 보이는지. 코드의 식이나 변수 이름은 뺀다.
  function secretLike(value) {
    if (!/^[\x21-\x7e]+$/.test(value) || /[()[\]{}<>]/.test(value) || /^[$%]/.test(value)) return false;
    if (/^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+$/.test(value)) return false; // os.environ, config.password
    if (/^[/~.]|:\//.test(value)) return false; // 경로와 주소
    if (/^0x[0-9a-f]+$/i.test(value)) return false; // 코드의 16진수
    // 글자, 숫자, 기호 가운데 둘 이상이 섞여 있어야 한다. my-app-secret 같은 이름은 글자뿐인 것으로 본다.
    const kinds = [/[A-Za-z]/, /[0-9]/, /[^A-Za-z0-9_.-]/].filter((kind) => kind.test(value)).length;
    return kinds >= 2;
  }
  // "API 키:" 같은 말 뒤에 온 것이 실제 키처럼 보이는지. 글자와 숫자가 섞인 긴 덩어리가 있어야 한다.
  // expires_in_3600, user_session_token_v2 같은 이름과 파일 이름은 덩어리마다 글자뿐이거나 숫자뿐이어서 빠진다.
  const mixed = (value) => /[0-9]/.test(value) && /[A-Za-z]/.test(value);
  function keyLike(value) {
    if (/^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$/.test(value)) return true;
    return value.split(/[_.+/=%-]+/).some((part) => part.length >= 12 && mixed(part));
  }
  const PASSPORT_CELL = /^(?:[A-Za-z][0-9]{8}|[A-Za-z][0-9]{3}[A-Za-z][0-9]{4})$/;
  const PASSPORT_HEADS = new Set("여권번호 여권 passport passportno passportnumber".split(" "));

  // 이름처럼 보이지만 이름이 아닌 말. 앞의 것은 이 말로 시작하면, 뒤의 것은 똑같으면 뺀다.
  const NOT_NAME_START =
    "이처 이러 이것 이곳 이들 전화 문의 주문 고객 신청 연락 이번 이름 이메 주소 주민 주식 주임 안내 안전 서비 서버 서울 이전 이후 전체 전산 전국 전자 전달 전송 구매 구분 구글 지점 지역 지금 지원 홍보 우리 한국 한글 한번 강사 조회 조직 조합 공장 공사 공지 방문 방법 성명 성별 성함 오늘 오전 오후 오류 임시 임대 임차 임직 정산 정책 하나 하루 원본 원장 천안 현재 현장 현황 진행 진료 차량 차장 배송 배달 남자 여자 여성 여러 여기 민원 송금 송장 양식 문자 권한 황금 추가 추천 변경 변호 함께 신입 신분 신한 윤리 서류 유효 유무".split(" ");
  const NOT_NAME = new Set(
    "이사 이상 이하 이용 이용자 이용료 이용권 이유 이미 이제 이런 이쪽 정보 정보는 정보를 정보가 유지 유선 유선상 임원 장소 장비 정규직 문서 문서는 문서를 고정 고유 신규 서명 전문가 전무 최고 최대 최소 최대한 최종 최종본 최근 남성 노동자 지정 미정 전부 모두 원래 주말 주간 장난아 진짜아 정말아 전혀아 이건아 추기경 주인공 주인장 조부모 조물주 원작자 주지사".split(" ")
  );
  const NOT_CITY = "다시 즉시 혹시 역시 잠시 동시 표시 임시 일시 정시 당시 반드시 무시 제시 공시 요구 연구 친구 누구 가구 기구 도구 입구 출구 청구 복구 욕구 야구 축구 농구".split(" ");
  // 표에서 이름과 주소가 들어 있는 칸의 제목
  const NAME_HEADS = new Set(
    "이름 성명 성함 고객명 회원명 직원명 사원명 환자명 학생명 담당자 담당자명 대표자 대표자명 예금주 수취인 수령인 신청인 신청자 계약자 작성자 받는분 받는사람 보내는분 보내는사람 고객이름 회원이름 직원이름".split(" ")
  );
  const ADDRESS_HEADS = new Set("주소 자택주소 집주소 배송지 배송주소 배송지주소 거주지 소재지 사업장주소 회사주소 도로명주소 지번주소 address".split(" "));
  const NAME_CELL = /^(?:[가-힣]{2,5}|[가-힣] [가-힣]{1,3}|[A-Za-z][A-Za-z.'-]*(?: [A-Za-z.'-]+){1,3})$/;
  // 다른 곳에서도 찾아볼 이름의 수. 수만 줄의 명단에서 느려지지 않게 한다.
  const MAX_NAMES = 500;

  // "구매팀 과장", "이번달 고객"의 앞부분은 이름이 아니다.
  const validName = (value) =>
    !(
      NOT_NAME.has(value) ||
      NOT_NAME_START.some((w) => value.startsWith(w)) ||
      /(?:감독|배우|작가|피디|선생|교수|박사|목사|검사|형사|사장|병장|실장|여사|장군)$/.test(value) || // "홍감독님"은 성에 직함을 붙인 말이다.
      /[팀점들달팅님부급별의는를에적날]$/.test(value) // "추운날씨"
    );
  const validAddress = (value) => !NOT_CITY.some((w) => value.startsWith(w + " ")); // "다시 위로 3"
  const addressKey = (value) => value.replace(/[ ,]/g, "");

  // 표의 한 줄을 칸으로 나눈다. 쉼표로 나눈 줄에서는 따옴표 안의 쉼표를 칸의 일부로 본다.
  function cellsOf(line, mark) {
    const cells = [];
    let start = 0;
    let quoted = false;
    for (let i = 0; i < line.length; i += 1) {
      if (line[i] === '"' && mark === ",") quoted = !quoted;
      else if (line[i] === mark && !quoted) {
        cells.push([start, i]);
        start = i + 1;
      }
    }
    cells.push([start, line.length]);
    return cells;
  }

  // 엑셀에서 복사한 표나 CSV에서 제목이 이름이나 주소인 칸의 값을 찾는다.
  function tableValues(text) {
    const found = [];
    const trim = (value) => value.replace(/^[ "\r]+|[ "\r]+$/g, "");
    let heads = [];
    let mark = "";
    let width = 0;
    let at = 0;
    for (const line of text.split("\n")) {
      const begin = at;
      at += line.length + 1;
      if (line.length > 10000) {
        heads = [];
        continue;
      }
      const cells = heads.length ? cellsOf(line, mark) : [];
      if (heads.length && cells.length === width) {
        for (const [i, label] of heads) {
          const cell = line.slice(...cells[i]);
          const value = trim(cell);
          const fits = label === "NAME" ? NAME_CELL.test(value)
            : label === "PASSPORT" ? PASSPORT_CELL.test(value) : value.length >= 5 && !value.startsWith("<");
          if (!fits) continue;
          const start = begin + cells[i][0] + cell.indexOf(value);
          const key = label === "ADDRESS" ? addressKey(value) : label === "PASSPORT" ? value.toUpperCase() : value;
          found.push({ label, start, end: start + value.length, value, key });
        }
        continue;
      }
      heads = [];
      for (const sign of "\t|,") {
        if (!line.includes(sign)) continue;
        const row = cellsOf(line, sign);
        const titles = row.map(([a, b]) => trim(line.slice(a, b)).replaceAll(" ", "").toLowerCase());
        // 들여 쓴 줄이나 "address, key = row"는 CSV의 제목이 아니라 코드다.
        if (sign === "," && (/^[ \t]/.test(line) || titles.some((title) => title.includes("=")))) continue;
        titles.forEach((title, i) => {
          if (NAME_HEADS.has(title)) heads.push([i, "NAME"]);
          else if (ADDRESS_HEADS.has(title)) heads.push([i, "ADDRESS"]);
          else if (PASSPORT_HEADS.has(title)) heads.push([i, "PASSPORT"]);
        });
        if (heads.length) {
          mark = sign;
          width = row.length;
          break;
        }
      }
    }
    return found;
  }

  // 겹치는 구간은 앞에 있는 규칙이 이긴다. value 그룹이 있으면 그 부분만 가린다.
  // 한글은 \w, \b에서 단어 문자가 아니므로 경계는 ASCII 문자 집합으로 직접 적는다.
  const RULES = [
    {
      label: "PRIVATE_KEY",
      // END가 없으면(잘린 로그) 안전하게 끝까지 가린다.
      pattern:
        // 표시 바로 뒤가 따옴표이면 키가 아니라 표시만 적은 코드다.
        /-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?=\s|\\|$)[\s\S]*?(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|$)/g,
    },
    {
      label: "JWT",
      pattern: /(?<![A-Za-z0-9])eyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*/g,
    },
    {
      label: "GITHUB_TOKEN",
      pattern: /gh[pousr]_[A-Za-z0-9_]{36,}|github_pat_[A-Za-z0-9_]{50,}/g,
    },
    {
      label: "AWS_KEY",
      pattern: /(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])/g,
    },
    {
      label: "AWS_SECRET",
      pattern:
        /secret_?access_?key["']?\s*[:=]\s*["']?(?<value>[A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])/dgi,
    },
    {
      label: "API_KEY", // OpenAI·Anthropic(sk-), Google(AIza), Slack(xox), Hugging Face(hf_), Stripe, GitLab
      pattern:
        /(?<![A-Za-z0-9_-])(?:sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}|hf_[A-Za-z0-9]{30,}|[sr]k_(?:live|test)_[0-9A-Za-z]{20,}|glpat-[A-Za-z0-9_-]{20,})(?![A-Za-z0-9_-])/g,
      valid: mixed,
    },
    {
      // Groq, Perplexity, xAI, NVIDIA, Tavily, Replicate, npm, Figma, Notion, Linear, Docker, Shopify, DigitalOcean,
      // Google OAuth, SendGrid, PyPI, Postman, 텔레그램 봇. 길이는 넉넉히 잡고 글자와 숫자가 섞인 것만 본다.
      label: "API_KEY",
      pattern:
        /(?<![A-Za-z0-9_-])(?:(?:gsk_|pplx-|xai-|nvapi-|tvly-|r8_|npm_|figd_|ntn_|lin_api_|dckr_pat_|shpat_|dop_v1_|ya29\.|GOCSPX-)[A-Za-z0-9_-]{24,}|SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{30,}|pypi-AgEI[A-Za-z0-9_-]{50,}|PMAK-[a-f0-9]{24}-[a-f0-9]{34}|[0-9]{8,10}:AA[A-Za-z0-9_-]{33})(?![A-Za-z0-9_-])/g,
      valid: mixed,
    },
    {
      label: "API_KEY", // HTTP 헤더의 인증 토큰
      pattern: /authorization["']?[ \t]{0,3}[:=][ \t]{0,3}["']?(?:bearer|basic|token)[ \t]{1,3}(?<value>[A-Za-z0-9._~+/=-]{8,512})/dgi,
    },
    {
      label: "API_KEY", // 문장으로 적은 키. "API 키: ...", "토큰은 ...", "인증키 ...", "Client Secret: ..."
      pattern:
        /(?:api[ _-]?(?:key|키)|(?:secret|시크릿|비밀|인증|서비스|service|access|액세스|엑세스)[ _-]?(?:key|키)|client[ _-]?secret|클라이언트[ ]?시크릿|token|토큰)(?:[은는이가을를도]|[ \t]?값[은는이]?)?[ \t]{0,3}[:=]?[ \t]{0,3}["'`]?(?<value>[A-Za-z0-9][A-Za-z0-9_.+/=%-]{14,254}[A-Za-z0-9=])(?![A-Za-z0-9_+/=%([{<$@:\\-])/dgi,
      valid: keyLike,
    },
    {
      label: "URL_PASSWORD",
      pattern: /[a-z][a-z0-9+.-]{1,20}:\/\/[^\s:/@]{0,256}:(?<value>[^\s/]{1,512})@/dgi,
      // 문서와 코드의 예시는 비밀번호가 아니다. user:pass@host, <password>, ${DB_PASSWORD}, %s
      valid: (value) => !/^(?:pass|password|passwd|pwd|<[^<>]+>|\$?\{.+\}|\$[A-Za-z_][A-Za-z0-9_]*|%[sd])$/i.test(value),
    },
    {
      label: "PASSWORD", // DB_PASSWORD=..., "password": "...", 비밀번호: ...
      pattern:
        /(?:password|passwd|passphrase|pwd|비밀번호|암호)(?:[_-][A-Za-z0-9_-]{0,20}|[0-9]{0,3})["']?[ \t]{0,3}[:=][ \t]{0,3}["']?(?<value>[^\s"',;]{6,128})/dgi,
      // 비밀번호는 숫자만으로 된 것도 흔하다.
      valid: (value) => secretLike(value) || /^[0-9]{6,}$/.test(value),
    },
    {
      label: "PASSWORD", // API_KEY=..., client_secret: ..., token = ...
      pattern:
        /(?:secret|token|api[_-]?key|access[_-]?key)(?:[_-][A-Za-z0-9_-]{0,20}|[0-9]{0,3})["']?[ \t]{0,3}[:=][ \t]{0,3}["']?(?<value>[^\s"',;]{8,128})/dgi,
      valid: secretLike,
    },
    {
      label: "EMAIL",
      pattern: /[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}/g,
      // git@github.com:owner/repo 는 이메일이 아니라 SSH 주소다.
      valid: (value) => !value.startsWith("git@"),
      key: (value) => value.toLowerCase(),
    },
    {
      label: "RRN",
      pattern: /(?<![0-9])(?<![0-9]\.)[0-9]{6}[- ]?[1-8][0-9]{6}(?![0-9]|\.[0-9])/g, // 소수의 일부는 뺀다.
      valid: validRrn,
      key: digits,
    },
    {
      label: "PASSPORT",
      // 영문 한 글자와 숫자는 상품 번호에도 흔하다. 앞에 "여권"이 있을 때만 찾는다.
      pattern:
        /(?:여권|passport)(?:[ \t]{0,2}(?:번호|number|no\.?))?[ \t]{0,2}[:：=#-]?[ \t]{0,2}(?<value>[A-Za-z][0-9]{8}|[A-Za-z][0-9]{3}[A-Za-z][0-9]{4})(?![0-9A-Za-z])/dgi,
      key: (value) => value.toUpperCase(),
    },
    {
      label: "CARD",
      pattern:
        /(?<![0-9A-Za-z])(?<![0-9]\.)(?:[2-69][0-9]{3}([ -]?)[0-9]{4}\1[0-9]{4}\1[0-9]{4}|3[47][0-9]{2}([ -]?)[0-9]{6}\2[0-9]{5})(?![0-9A-Za-z]|\.[0-9])/g,
      valid: validCard,
      key: digits,
    },
    {
      label: "BRN",
      // 하이픈이 없으면 흔한 10자리 숫자와 구별되지 않아, 앞에 "사업자"가 있을 때만 찾는다.
      pattern:
        /(?:(?<![0-9A-Za-z-])(?=[0-9]{3}-[0-9]{2}-[0-9]{5}(?![0-9A-Za-z]|-[0-9]))|사업자[^0-9\n]{0,12}(?=[0-9]{10}(?![0-9A-Za-z]|-[0-9])))(?<value>[0-9]{3}-?[0-9]{2}-?[0-9]{5})/dg,
      valid: validBrn,
      key: digits,
    },
    {
      label: "ACCOUNT",
      // 앞뒤에 은행 이름이나 "계좌" 같은 말이 있을 때만 찾는다.
      pattern:
        /(?:계좌|입금|송금|이체|은행|뱅크|(?<![A-Za-z])[Aa][Cc][Cc][Oo][Uu][Nn][Tt])[^0-9\n]{0,12}(?<value>[0-9]{2,6}(?:-[0-9]{1,8}){1,4}|[0-9]{10,14})(?![0-9A-Za-z]|-[0-9])/dg,
      valid: validAccount,
      key: digits,
    },
    {
      label: "ACCOUNT",
      // "국민 123456-04-123456"처럼 은행 이름만 바로 붙은 경우. "우리", "하나"는 흔한 말이라 하이픈이 있어야 한다.
      pattern:
        /(?<![A-Za-z])(?:국민|신한|우리|하나|농협|기업|수협|제일|씨티|산업|부산|대구|광주|전북|경남|제주|신협|우체국|새마을금고|카카오뱅크|카카오|토스뱅크|토스|케이뱅크|아이엠뱅크|KB|NH|IBK|SC|KDB|MG)[ :)]{0,3}(?<value>[0-9]{2,6}(?:-[0-9]{1,8}){1,4})(?![0-9A-Za-z]|-[0-9])/dg,
      valid: validAccount,
      key: digits,
    },
    {
      label: "ACCOUNT",
      // "123456-04-123456 국민은행"처럼 뒤에 붙은 경우.
      pattern:
        /(?<![0-9A-Za-z-])[0-9]{2,6}(?:-[0-9]{1,8}){1,4}(?=[ (]{0,3}(?:국민|신한|우리|하나|농협|기업|수협|제일|씨티|산업|부산|대구|광주|전북|경남|제주|신협|우체국|새마을금고|카카오뱅크|카카오|토스뱅크|토스|케이뱅크|아이엠뱅크|KB|NH|IBK|SC|KDB|MG))/g,
      valid: validAccount,
      key: digits,
    },
    {
      label: "DRIVER", // 지역-연도-일련번호-확인번호
      pattern: /(?<![0-9A-Za-z-])(?:1[1-9]|2[0-8])-[0-9]{2}-[0-9]{6}-[0-9]{2}(?![0-9A-Za-z]|-[0-9])/g,
      key: digits,
    },
    {
      label: "DRIVER", // 하이픈이 없으면 앞에 "면허"가 있을 때만 찾는다.
      pattern: /면허[^0-9\n]{0,12}(?<value>(?:1[1-9]|2[0-8])-?[0-9]{2}-?[0-9]{6}-?[0-9]{2})(?![0-9A-Za-z]|-[0-9])/dg,
      key: digits,
    },
    {
      label: "PHONE",
      pattern:
        /(?<![0-9A-Za-z])(?<![0-9]\.)(?:\+?82[- .]?(?:\(0\)|0)?|0)1[016789][- .]?[0-9]{3,4}[- .]?[0-9]{4}(?![0-9A-Za-z])/g,
      key: phoneKey,
    },
    {
      label: "PHONE",
      // 유선전화는 지역번호 뒤에 하이픈이나 괄호가 있을 때만 찾는다.
      pattern: /(?<![0-9A-Za-z-])\(?0(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|50[2-8]?)[-)][ ]?[0-9]{3,4}-[0-9]{4}(?![0-9A-Za-z]|-[0-9])/g,
      key: phoneKey,
    },
    // 이름에는 정해진 형식이 없다. 앞뒤에 이름이라는 단서가 있을 때만 찾는다.
    {
      label: "NAME", // "이름: 홍길동", "name": "홍길동"
      pattern:
        /(?:이름|성명|성함|고객명|회원명|직원명|사원명|환자명|학생명|담당자명?|대표자명?|예금주|수취인|수령인|신청[인자]|계약자|작성자|받는 ?(?:분|사람)|보내는 ?(?:분|사람)|(?<![A-Za-z])[Nn][Aa][Mm][Ee])["'”’]?[ \t]*[:：=][ \t]*["'“‘]?(?<value>(?:[김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추]|남궁|황보|제갈|사공|선우|독고)[가-힣]{1,2})(?=[^가-힣]|$|님|씨|입니다|이고|이며|이라|이에요|예요|은|는|이|가|을|를|의|과|와|에게|께|귀하|외)/dg,
      valid: validName,
    },
    {
      label: "NAME", // "이름은 홍길동입니다"
      pattern:
        /(?:이름|성명|성함)(?:은|는)[ \t]+(?<value>(?:[김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추]|남궁|황보|제갈|사공|선우|독고)[가-힣]{2})(?=입니다|이고|이며|이에요|예요|이라|님|씨|[.,\n]|$)/dg,
      valid: validName,
    },
    {
      label: "NAME", // "홍길동 과장님", "홍길동 씨"
      pattern:
        /(?<![가-힣])(?<value>(?:[김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추]|남궁|황보|제갈|사공|선우|독고)[가-힣]{2})(?=[ \t]?(?:님|씨)(?![가-힣]{2})|[ \t]{0,2}(?:대표|이사|상무|전무|부장|차장|과장|대리|사원|주임|팀장|실장|본부장|점장|원장|교수|선생|변호사|세무사|회계사|간호사|기사|매니저|고객|회원|환자|학생|어르신)(?:님|$|[^가-힣]|[은는이가을를의께]))/dg,
      valid: validName,
    },
    {
      label: "NAME", // "홍길동 010-1234-5678"
      pattern:
        /(?<![가-힣])(?<value>(?:[김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추]|남궁|황보|제갈|사공|선우|독고)[가-힣]{2})(?=[ \t,:\/(|]{1,3}(?:\+?82[- .]?(?:\(0\)|0)?|0)1[016789][- .]?[0-9]{3,4}[- .]?[0-9]{4}(?![0-9A-Za-z]))/dg,
      valid: validName,
    },
    {
      label: "ADDRESS", // 시·도나 시·군·구로 시작하고 도로명이나 동에 번지가 붙은 것
      pattern:
        /(?<![가-힣0-9])(?:(?:(?:서울(?:특별시|시)?|(?:부산|대구|인천|광주|대전|울산)(?:광역시|시)?|세종(?:특별자치시|시)?|경기도?|강원(?:특별자치도|도)?|충청[남북]도|충[남북]|전라[남북]도|전북(?:특별자치도)?|전남|경상[남북]도|경[남북]|제주(?:특별자치도|도)?)[ ]{1,2}(?:[가-힣]{1,4}[시군구][ ]{1,2}){0,2}|[가-힣]{1,4}[시군구][ ]{1,2}[가-힣]{1,4}[시군구][ ]{1,2})(?:[가-힣0-9]{1,6}[읍면][ ]{1,2})?(?:[가-힣0-9·]{1,12}(?:(?<!으)로|길)(?:[ ]?[0-9]{1,4}(?:번|[가-라])?길)?[ ]?[0-9]{1,5}(?:-[0-9]{1,5})?|(?:[가-힣0-9]{1,8}[동리]|[가-힣]{1,4}[0-9]가)[ ](?:산[ ]?)?[0-9]{1,5}(?:-[0-9]{1,5})?(?:번지)?)|[가-힣]{1,4}[시군구][ ]{1,2}(?:[가-힣0-9]{1,6}[읍면][ ]{1,2})?[가-힣0-9·]{1,12}(?:(?<!으)로|길)(?:[ ]?[0-9]{1,4}(?:번|[가-라])?길)?[ ]?[0-9]{1,5}(?:-[0-9]{1,5})?)(?![0-9]|[ ]?(?:개|명|회|시|분|월|일|원|년|배|차|건|주|위|단|등|점|초|억|만|천|%|번(?!지|길)))(?:,?[ ]?(?:\([가-힣0-9 ,]{1,30}\)|[가-힣A-Za-z0-9]{1,20}(?:아파트|빌딩|타워|빌라|오피스텔|맨션|상가|APT)|[0-9A-Za-z가-힣]{1,5}동(?![가-힣])|(?:지하[ ]?)?[BF]?[0-9]{1,4}(?:층|호|F))(?![0-9])){0,5}/g,
      valid: validAddress,
      key: addressKey,
    },
  ];

  // WORD는 회사나 사용자가 정한 금칙어. 규칙이 아니라 설정에서 온다.
  const LABELS = [...new Set(RULES.map((rule) => rule.label)), "WORD"];
  const NAMES = {
    PRIVATE_KEY: "개인키",
    JWT: "JWT",
    GITHUB_TOKEN: "GitHub 토큰",
    AWS_KEY: "AWS 액세스 키 ID",
    AWS_SECRET: "AWS 시크릿 액세스 키",
    API_KEY: "API 키·인증 토큰",
    URL_PASSWORD: "접속 URL의 비밀번호",
    PASSWORD: "설정의 비밀번호·비밀값",
    EMAIL: "이메일",
    RRN: "주민등록번호·외국인등록번호",
    PASSPORT: "여권번호",
    CARD: "카드번호",
    BRN: "사업자등록번호",
    ACCOUNT: "계좌번호",
    DRIVER: "운전면허번호",
    PHONE: "전화번호",
    NAME: "이름",
    ADDRESS: "주소",
    WORD: "금칙어",
  };
  const PRIORITY = Object.fromEntries(LABELS.map((label, i) => [label, i]));
  const PLACEHOLDER = `<(?:${LABELS.join("|")})_[0-9]+>`;
  const MARK = new RegExp(`(?<![0-9A-Za-z_])<?((?:${LABELS.join("|")})_[0-9]+)(?![0-9A-Za-z_])>?`, "g");
  const IS_PLACEHOLDER = new RegExp(`^${PLACEHOLDER}$`);

  // 대소문자는 구별하지 않는다. 영문·숫자로 시작하거나 끝나는 말은 다른 낱말의 일부이면 찾지 않는다.
  function wordPattern(words) {
    const parts = [...words]
      .sort((a, b) => b.length - a.length)
      .map(
        (word) =>
          (/^[0-9A-Za-z]/.test(word) ? "(?<![0-9A-Za-z])" : "") +
          word.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&") +
          (/[0-9A-Za-z]$/.test(word) ? "(?![0-9A-Za-z])" : "")
      );
    return parts.length ? new RegExp(parts.join("|"), "gi") : null;
  }

  // 민감정보의 위치를 앞에서부터 순서대로, 겹치지 않게 돌려준다. known은 앞에서 이미 이름으로 찾은 말.
  // rank는 종류마다 얼마나 엄하게 다루는지(작을수록 엄함)를 돌려준다. 겹치면 엄한 쪽을 남긴다.
  // 금칙어를 막기로 정했는데 그 말이 든 이메일만 남으면, 이메일을 그대로 보낼 때 금칙어도 함께 나간다.
  function find(text, skip = [], words = [], known = [], rank = () => 0) {
    const found = [];
    for (const rule of RULES) {
      if (skip.includes(rule.label)) continue;
      for (const match of text.matchAll(rule.pattern)) {
        const grouped = match.groups && match.groups.value !== undefined;
        const value = grouped ? match.groups.value : match[0];
        if (IS_PLACEHOLDER.test(value) || (rule.valid && !rule.valid(value))) continue;
        const start = grouped ? match.indices.groups.value[0] : match.index;
        found.push({
          label: rule.label,
          start,
          end: start + value.length,
          value,
          key: rule.key ? rule.key(value) : value,
        });
      }
    }
    for (const f of tableValues(text)) if (!skip.includes(f.label)) found.push(f);
    if (!skip.includes("NAME")) {
      // 한 번 이름으로 찾은 말은 단서가 없는 곳에서도 찾는다.
      const names = [...new Set([...found.filter((f) => f.label === "NAME").map((f) => f.key), ...known])]
        .filter((name) => name.length > 2)
        .slice(0, MAX_NAMES);
      if (names.length) {
        const again = new RegExp(names.map((n) => n.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&")).join("|"), "g");
        for (const m of text.matchAll(again)) {
          found.push({ label: "NAME", start: m.index, end: m.index + m[0].length, value: m[0], key: m[0] });
        }
      }
    }
    const pattern = skip.includes("WORD") ? null : wordPattern(words);
    if (pattern) {
      // 이미 가린 <EMAIL_1> 안의 글자는 금칙어로 보지 않는다.
      const marks = [...text.matchAll(new RegExp(PLACEHOLDER, "g"))].map((m) => [m.index, m.index + m[0].length]);
      for (const match of text.matchAll(pattern)) {
        const [start, end, value] = [match.index, match.index + match[0].length, match[0]];
        if (marks.some(([a, b]) => a < end && start < b)) continue;
        found.push({ label: "WORD", start, end, value, key: value.toLowerCase() });
      }
    }
    const order = (a, b) => rank(a.label) - rank(b.label) || PRIORITY[a.label] - PRIORITY[b.label];
    found.sort((a, b) => a.start - b.start || order(a, b));
    const result = [];
    for (const f of found) {
      const last = result[result.length - 1];
      if (!last || f.start >= last.end) result.push(f);
      else if (order(f, last) < 0) result[result.length - 1] = f;
    }
    return result;
  }

  // 같은 값에 같은 번호를 붙인다. 원본 값은 이 객체의 메모리에만 있다.
  class Masker {
    constructor(skip = [], words = []) {
      this.skip = skip;
      this.words = words;
      this.names = new Map();
      this.originals = new Map(); // 표시(EMAIL_1) → 처음 본 원래 값
      this.reserved = new Set();
      this.next = new Map(); // 종류별로 다음에 쓸 번호. 값이 많아도 1번부터 다시 세지 않는다.
      this.rank = undefined; // 겹칠 때 남길 쪽을 정하는 함수. find의 rank.
    }

    // 입력에 이미 있는 <EMAIL_1> 같은 표시와 번호가 겹치지 않게 한다.
    reserve(text) {
      for (const name of text.match(new RegExp(PLACEHOLDER, "g")) || []) this.reserved.add(name);
    }

    nameOf(finding) {
      const key = `${finding.label}\u0000${finding.key}`;
      if (!this.names.has(key)) {
        let n = this.next.get(finding.label) || 1;
        while (this.reserved.has(`<${finding.label}_${n}>`)) n += 1;
        this.next.set(finding.label, n + 1);
        this.names.set(key, `<${finding.label}_${n}>`);
        this.reserved.add(this.names.get(key));
        this.originals.set(this.names.get(key).slice(1, -1), finding.value);
      }
      return this.names.get(key);
    }

    find(text) {
      const known = [...this.originals].filter(([name]) => name.startsWith("NAME_")).map(([, value]) => value);
      return find(text, this.skip, this.words, known, this.rank);
    }

    // wants를 주면 그 조건에 맞는 것만 가린다.
    mask(text, wants = () => true) {
      this.reserve(text);
      let out = "";
      let pos = 0;
      for (const f of this.find(text).filter(wants)) {
        out += text.slice(pos, f.start) + this.nameOf(f);
        pos = f.end;
      }
      return out + text.slice(pos);
    }

    // 이 객체가 가린 표시의 위치와 원래 값. AI의 답변에서는 꺾쇠가 사라지기도 해서 꺾쇠가 없어도 찾는다.
    marks(text) {
      const found = [];
      for (const m of text.matchAll(MARK)) {
        const value = this.originals.get(m[1]);
        if (value !== undefined) found.push({ start: m.index, end: m.index + m[0].length, name: m[1], value });
      }
      return found;
    }

    restore(text) {
      let out = "";
      let pos = 0;
      for (const m of this.marks(text)) {
        out += text.slice(pos, m.start) + m.value;
        pos = m.end;
      }
      return out + text.slice(pos);
    }
  }

  // 관리자에게 보고할 때 쓰는, 일부를 가린 값. 원본 전체는 어디에도 보내지 않는다.
  function hint(label, value) {
    const d = digits(value);
    switch (label) {
      case "PRIVATE_KEY":
        return "(개인키)";
      case "URL_PASSWORD":
      case "PASSWORD":
        return `(비밀번호 ${value.length}자)`;
      case "PASSPORT":
        return `${value[0].toUpperCase()}****${value.slice(-4).toUpperCase()}`;
      case "DRIVER":
        return `${d.slice(0, 2)}-${d.slice(2, 4)}-******-**`;
      case "EMAIL":
        return `${value[0]}***${value.slice(value.indexOf("@"))}`;
      case "RRN":
        return `${d.slice(0, 6)}-${d[6]}******`;
      case "CARD":
        return `${d.slice(0, 4)}-****-****-${d.slice(-4)}`;
      case "BRN":
        return `${d.slice(0, 3)}-**-*****`;
      case "ACCOUNT":
        return `****${d.slice(-4)}`;
      case "WORD":
        return value[0] + "*".repeat(Math.min(value.length - 1, 8));
      case "PHONE":
        return `${/^02/.test(d) ? "02" : phoneKey(value).slice(0, 3)}-****-${d.slice(-4)}`;
      case "NAME":
        return value[0] + "**";
      case "ADDRESS":
        return value.slice(0, 2) + " ***"; // 시·도까지만
      default:
        // 짧은 값은 앞뒤 네 글자만 보여도 거의 다 드러난다.
        return value.length >= 16 ? `${value.slice(0, 4)}…${value.slice(-4)}` : `(키 ${value.length}자)`;
    }
  }

  // 건수 정책이 세는 개인정보. 키와 비밀번호, 사업자등록번호, 금칙어는 사람의 정보가 아니어서 세지 않는다.
  const PERSONAL = ["EMAIL", "RRN", "PASSPORT", "CARD", "ACCOUNT", "DRIVER", "PHONE", "NAME", "ADDRESS"];
  // 조합 정책. 이름이 이 종류와 같은 줄(표의 같은 행)에 있으면 걸린다.
  const COMBOS = { contact: ["PHONE", "EMAIL"], account: ["ACCOUNT"], id: ["RRN", "PASSPORT", "DRIVER"] };
  const COMBO_NAMES = {
    contact: "이름과 연락처(전화번호, 이메일)",
    account: "이름과 계좌번호",
    id: "이름과 주민등록번호·여권번호·운전면허번호",
  };

  // 건수 정책과 조합 정책이 보는 것. 서로 다른 개인정보의 수(count)와 조합마다 걸린 줄의 수(combos)를 돌려준다.
  // 한 건은 서로 다른 값 하나다. 같은 전화번호가 100번 나와도 1건이다.
  // 이미 가린 표시(<PHONE_1>)도 값 하나로 센다. 여러 번에 나눠 붙여넣어도 보낼 때는 함께 세려는 것이다.
  // 조합은 이름과 상대 종류가 같은 줄에 있을 때만 본다. 걸리지 않은 조합은 돌려주지 않는다.
  function judge(text, findings) {
    const items = findings.filter((f) => PERSONAL.includes(f.label)).map((f) => [f.label, f.key, f.start]);
    for (const m of text.matchAll(new RegExp(PLACEHOLDER, "g"))) {
      const label = m[0].slice(1, m[0].lastIndexOf("_"));
      if (PERSONAL.includes(label)) items.push([label, m[0], m.index]);
    }
    items.sort((a, b) => a[2] - b[2]);
    const lines = [];
    let line = new Set();
    let from = 0;
    for (const [label, , start] of items) {
      if (text.slice(from, start).includes("\n")) lines.push((line = new Set()));
      else if (!lines.length) lines.push(line);
      line.add(label);
      from = start;
    }
    const combos = {};
    for (const [name, partners] of Object.entries(COMBOS)) {
      const n = lines.filter((labels) => labels.has("NAME") && partners.some((label) => labels.has(label))).length;
      if (n) combos[name] = n;
    }
    return { count: new Set(items.map(([label, key]) => `${label}\u0000${key}`)).size, combos };
  }

  // 건수 정책(limit)과 조합 정책(combos)에 걸린 이유를 문장으로 돌려준다. 걸리지 않았으면 빈 배열.
  function why(text, findings, { limit = 0, combos = [] } = {}) {
    if (!limit && !combos.length) return [];
    const judged = judge(text, findings);
    return [
      ...(limit && judged.count >= limit
        ? [`개인정보가 ${judged.count}건 들어 있습니다. 한 번에 ${limit}건 이상은 보낼 수 없습니다.`] : []),
      ...combos.filter((name) => judged.combos[name])
        .map((name) => `${COMBO_NAMES[name]}가 같은 줄에 있습니다. (${judged.combos[name]}줄)`),
    ];
  }

  // 정책 하나로 글 하나가 어떻게 처리되는지. 관리 화면의 "시험해 보기"가 쓴다. 확장이 보낼 때 하는 판단과 같다.
  // result는 block(막음), warn(직원에게 물어봄), mask(가려서 보냄), pass(그대로 보냄).
  // masked는 가릴 수 있는 것을 모두 가린 글. 막을 때는 보내지 않으므로 없다.
  function decide(text, { actions = {}, words = [], limit = 0, combos = [] } = {}) {
    const actionOf = (label) => actions[label] || "mask";
    const strict = { block: 0, mask: 1, warn: 2 };
    const m = new Masker(LABELS.filter((label) => actionOf(label) === "allow"), words);
    m.rank = (label) => strict[actionOf(label)] ?? 1;
    const found = m.find(text);
    const reasons = why(text, found, { limit, combos });
    const kinds = [...new Set(found.filter((f) => actionOf(f.label) === "block").map((f) => f.label))];
    const has = (action) => found.some((f) => actionOf(f.label) === action);
    const result = reasons.length || kinds.length ? "block" : has("warn") ? "warn" : has("mask") ? "mask" : "pass";
    const seen = new Map();
    for (const f of found) {
      const id = `${f.label}\u0000${f.key}`;
      if (!seen.has(id)) seen.set(id, { label: f.label, value: hint(f.label, f.value), action: actionOf(f.label), times: 0 });
      seen.get(id).times += 1;
    }
    return {
      result,
      reasons: [...kinds.map((label) => `${NAMES[label]}: "막기"로 정해져 있습니다.`), ...reasons],
      findings: [...seen.values()],
      count: judge(text, found).count,
      masked: result === "block" ? "" : m.mask(text),
    };
  }

  const api = { LABELS, NAMES, PERSONAL, COMBOS, COMBO_NAMES, find, judge, why, decide, Masker, hint };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.garigae = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
