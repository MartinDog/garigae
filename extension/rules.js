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

  // 겹치는 구간은 앞에 있는 규칙이 이긴다. value 그룹이 있으면 그 부분만 가린다.
  // 한글은 \w, \b에서 단어 문자가 아니므로 경계는 ASCII 문자 집합으로 직접 적는다.
  const RULES = [
    {
      label: "PRIVATE_KEY",
      // END가 없으면(잘린 로그) 안전하게 끝까지 가린다.
      pattern:
        /-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|$)/g,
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
      label: "URL_PASSWORD",
      pattern: /[a-z][a-z0-9+.-]{1,20}:\/\/[^\s:/@]{0,256}:(?<value>[^\s/]{1,512})@/dgi,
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
      pattern: /(?<![0-9])[0-9]{6}[- ]?[1-8][0-9]{6}(?![0-9])/g,
      valid: validRrn,
      key: digits,
    },
    {
      label: "CARD",
      pattern:
        /(?<![0-9A-Za-z])(?<![0-9]\.)(?:[2-69][0-9]{3}([ -]?)[0-9]{4}\1[0-9]{4}\1[0-9]{4}|3[47][0-9]{2}([ -]?)[0-9]{6}\2[0-9]{5})(?![0-9A-Za-z])/g,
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
      label: "PHONE",
      pattern:
        /(?<![0-9A-Za-z])(?<![0-9]\.)(?:\+?82[- .]?(?:\(0\)|0)?|0)1[016789][- .]?[0-9]{3,4}[- .]?[0-9]{4}(?![0-9A-Za-z])/g,
      key: phoneKey,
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
    URL_PASSWORD: "접속 URL의 비밀번호",
    EMAIL: "이메일",
    RRN: "주민등록번호·외국인등록번호",
    CARD: "카드번호",
    BRN: "사업자등록번호",
    ACCOUNT: "계좌번호",
    PHONE: "휴대폰 번호",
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

  // 민감정보의 위치를 앞에서부터 순서대로, 겹치지 않게 돌려준다.
  function find(text, skip = [], words = []) {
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
    found.sort((a, b) => a.start - b.start || PRIORITY[a.label] - PRIORITY[b.label]);
    const result = [];
    for (const f of found) {
      const last = result[result.length - 1];
      if (!last || f.start >= last.end) result.push(f);
      else if (PRIORITY[f.label] < PRIORITY[last.label]) result[result.length - 1] = f;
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
    }

    // 입력에 이미 있는 <EMAIL_1> 같은 표시와 번호가 겹치지 않게 한다.
    reserve(text) {
      for (const name of text.match(new RegExp(PLACEHOLDER, "g")) || []) this.reserved.add(name);
    }

    nameOf(finding) {
      const key = `${finding.label}\u0000${finding.key}`;
      if (!this.names.has(key)) {
        let n = 1;
        while (this.reserved.has(`<${finding.label}_${n}>`)) n += 1;
        this.names.set(key, `<${finding.label}_${n}>`);
        this.reserved.add(this.names.get(key));
        this.originals.set(this.names.get(key).slice(1, -1), finding.value);
      }
      return this.names.get(key);
    }

    find(text) {
      return find(text, this.skip, this.words);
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

  // 관리자에게 보고할 때 쓰는, 일부만 보이는 값. 원본 전체는 어디에도 보내지 않는다.
  function hint(label, value) {
    const d = digits(value);
    switch (label) {
      case "PRIVATE_KEY":
        return "(개인키)";
      case "URL_PASSWORD":
        return `(비밀번호 ${value.length}자)`;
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
        return `${phoneKey(value).slice(0, 3)}-****-${d.slice(-4)}`;
      default:
        return `${value.slice(0, 4)}…${value.slice(-4)}`;
    }
  }

  const api = { LABELS, NAMES, find, Masker, hint };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.garigae = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
