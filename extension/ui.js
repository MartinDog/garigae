// 사이트 위에 띄우는 알림, 물음, 작은 말풍선.
// 원래 값이 보일 수 있으므로 닫힌 섀도 DOM에 그려 사이트의 스크립트가 읽지 못하게 한다.
// 사이트의 보안 정책(CSP, Trusted Types)에 걸리지 않도록 innerHTML과 style 속성 글자는 쓰지 않는다.
(function (root) {
  "use strict";
  const FONT = '14px/1.5 system-ui, -apple-system, "Segoe UI", "Malgun Gothic", sans-serif';

  function el(tag, style, ...children) {
    const node = document.createElement(tag);
    Object.assign(node.style, style);
    node.append(...children);
    return node;
  }

  function layer(id) {
    const host = document.createElement("div");
    host.id = id;
    const shadow = host.attachShadow({ mode: "closed" });
    return {
      host,
      show(node) {
        shadow.replaceChildren(node);
        if (!host.isConnected) document.documentElement.append(host);
      },
      hide: () => host.remove(),
    };
  }

  const toastLayer = layer("garigae-toast");
  const askLayer = layer("garigae-ask");
  const tipLayer = layer("garigae-tip");
  const barLayer = layer("garigae-bar");
  const layers = [toastLayer, askLayer, tipLayer, barLayer];

  let toastTimer;
  function toast(message, warn) {
    const box = el("div", {
      position: "fixed", zIndex: 2147483647, right: "16px", bottom: "16px", maxWidth: "360px",
      padding: "12px 14px", borderRadius: "6px", font: FONT, color: "#fff", whiteSpace: "pre-line",
      background: warn ? "#b42318" : "#1f2937", boxShadow: "0 4px 16px rgba(0,0,0,.3)",
    }, message);
    box.setAttribute("role", warn ? "alert" : "status");
    toastLayer.show(box);
    clearTimeout(toastTimer);
    toastTimer = setTimeout(toastLayer.hide, warn ? 12000 : 7000);
  }

  function button(label, primary) {
    const node = el("button", {
      font: FONT, padding: "6px 14px", borderRadius: "4px", cursor: "pointer",
      border: `1px solid ${primary ? "#1f5fa8" : "#8a8a8a"}`,
      background: primary ? "#1f5fa8" : "#f5f5f5", color: primary ? "#fff" : "#1a1a1a",
    }, label);
    node.type = "button";
    return node;
  }

  // 고른 단추의 값을 돌려준다. Esc나 바깥을 누르면 null.
  // 이미 물어보는 중이면 새로 띄우지 않고 그 창을 다시 앞으로 가져온다.
  let asking = null;
  function ask(title, lines, choices) {
    if (asking) {
      asking.front();
      return Promise.resolve(null);
    }
    return new Promise((resolve) => {
      const finish = (value) => {
        asking = null;
        askLayer.hide();
        resolve(value);
      };
      const buttons = choices.map(([value, label], i) => {
        const node = button(label, i === 0);
        node.addEventListener("click", (event) => {
          if (event.isTrusted) finish(value); // 사이트의 스크립트가 대신 누르지 못하게 한다.
        });
        return node;
      });
      const heading = el("div", { fontWeight: "600", fontSize: "15px", marginBottom: "8px" }, title);
      heading.id = "title";
      const box = el("div", {
        width: "min(440px, calc(100vw - 32px))", boxSizing: "border-box", padding: "18px 20px",
        background: "#fff", color: "#1a1a1a", font: FONT, borderRadius: "6px", border: "1px solid #8a8a8a",
        boxShadow: "0 12px 40px rgba(0,0,0,.35)",
      },
        heading,
        ...lines.map((line) => el("div", { marginBottom: "6px", overflowWrap: "anywhere" }, line)),
        el("div", { display: "flex", flexWrap: "wrap", justifyContent: "flex-end", gap: "8px", marginTop: "14px" }, ...buttons));
      box.setAttribute("role", "alertdialog");
      box.setAttribute("aria-modal", "true");
      box.setAttribute("aria-labelledby", "title");
      const back = el("div", {
        position: "fixed", inset: "0", zIndex: 2147483647, display: "flex", alignItems: "center",
        justifyContent: "center", background: "rgba(0,0,0,.4)",
      }, box);
      back.addEventListener("click", (event) => {
        if (event.target === back) finish(null);
      });
      back.addEventListener("keydown", (event) => {
        event.stopPropagation();
        if (event.key === "Escape") finish(null);
        if (event.key !== "Tab") return;
        // 창 밖으로 초점이 나가지 않게 한다.
        event.preventDefault();
        const at = buttons.findIndex((node) => node.matches(":focus"));
        buttons[(at + (event.shiftKey ? buttons.length - 1 : 1)) % buttons.length].focus();
      });
      const front = () => {
        askLayer.show(back);
        // 초점을 바로 되가져가는 편집기가 있다. 몇 번 더 확인해, Enter가 입력창으로 가지 않게 한다.
        for (const wait of [0, 50, 150, 400]) {
          setTimeout(() => {
            if (askLayer.host.isConnected && document.activeElement !== askLayer.host) buttons[0].focus();
          }, wait);
        }
        buttons[0].focus();
      };
      asking = { front };
      front();
    });
  }

  function place(node, rect) {
    // 글자 바로 위에, 자리가 없으면 아래에 둔다.
    const { width, height } = node.getBoundingClientRect();
    const top = rect.top - height - 6;
    node.style.left = `${Math.max(8, Math.min(rect.left, innerWidth - width - 8))}px`;
    node.style.top = `${top < 8 ? Math.min(rect.bottom + 6, innerHeight - height - 8) : top}px`;
  }

  function tip(rect, title, value) {
    const node = el("div", {
      position: "fixed", zIndex: 2147483647, maxWidth: "min(420px, calc(100vw - 16px))", boxSizing: "border-box",
      padding: "6px 10px", borderRadius: "4px", font: FONT, background: "#1f2937", color: "#fff",
      whiteSpace: "pre-wrap", overflowWrap: "anywhere", pointerEvents: "none",
      boxShadow: "0 4px 16px rgba(0,0,0,.3)",
    },
      el("div", { fontSize: "12px", color: "#cbd5e1" }, title),
      value.length > 300 ? value.slice(0, 300) + "…" : value);
    tipLayer.show(node);
    place(node, rect);
  }

  function bar(rect, label, onClick) {
    const node = button(label, true);
    Object.assign(node.style, { position: "fixed", zIndex: 2147483647, boxShadow: "0 4px 16px rgba(0,0,0,.3)" });
    // 누를 때 선택한 글이 풀리지 않게 한다.
    node.addEventListener("mousedown", (event) => event.preventDefault());
    node.addEventListener("click", (event) => event.isTrusted && onClick());
    barLayer.show(node);
    place(node, rect);
  }

  root.garigaeUi = {
    toast, ask, tip, bar,
    hideTip: tipLayer.hide,
    hideBar: barLayer.hide,
    // 우리가 띄운 화면에서 난 이벤트인지
    owns: (event) => event.composedPath().some((node) => layers.some((l) => l.host === node)),
  };
})(globalThis);
