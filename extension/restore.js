// 답변에 나온 <EMAIL_1> 같은 표시의 원래 값을 보여 주고, 원래 값으로 바꿔 복사한다.
// 사이트의 글은 고치지 않는다. 고치면 원래 값이 사이트에 넘어간다.
(function (root) {
  "use strict";
  const ui = root.garigaeUi;
  const EDITOR = 'textarea, input, [contenteditable]:not([contenteditable="false"])';

  // getMasker: 지금 보고 있는 대화의 Masker. isBusy: 입력창을 고치는 중인지.
  function start(getMasker, isBusy) {
    let shown = false;
    let waiting = null;

    function markAt(x, y) {
      const range = document.caretRangeFromPoint && document.caretRangeFromPoint(x, y);
      const node = range && range.startContainer;
      if (!node || node.nodeType !== Node.TEXT_NODE) return null;
      for (const mark of getMasker().marks(node.data)) {
        if (range.startOffset < mark.start || range.startOffset > mark.end) continue;
        const area = document.createRange();
        area.setStart(node, mark.start);
        area.setEnd(node, mark.end);
        const rect = [...area.getClientRects()].find(
          (r) => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom
        );
        if (rect) return { mark, rect };
      }
      return null;
    }

    function hideTip() {
      if (shown) ui.hideTip();
      shown = false;
    }

    window.addEventListener("pointermove", (event) => {
      if (waiting || !event.isTrusted || !getMasker().originals.size) return;
      waiting = setTimeout(() => {
        waiting = null;
        const hit = markAt(event.clientX, event.clientY);
        if (!hit) return hideTip();
        ui.tip(hit.rect, "가린 원래 값 (이 탭에서만 보입니다)", hit.mark.value);
        shown = true;
      }, 80);
    }, true);
    window.addEventListener("scroll", () => { hideTip(); ui.hideBar(); }, true);

    let selecting;
    document.addEventListener("selectionchange", () => {
      clearTimeout(selecting);
      selecting = setTimeout(offerCopy, 200);
    });

    function offerCopy() {
      const selection = document.getSelection();
      const masker = getMasker();
      if (isBusy() || !masker.originals.size || !selection.rangeCount || selection.isCollapsed) return ui.hideBar();
      const parent = selection.anchorNode && (selection.anchorNode.parentElement || selection.anchorNode);
      if (!(parent instanceof Element) || parent.closest(EDITOR)) return ui.hideBar();
      const text = selection.toString();
      const count = new Set(masker.marks(text).map((mark) => mark.name)).size;
      if (!count) return ui.hideBar();
      ui.bar(selection.getRangeAt(0).getBoundingClientRect(), `원래 값으로 복사 (${count}개)`, async () => {
        ui.hideBar();
        try {
          await navigator.clipboard.writeText(masker.restore(text));
          ui.toast("garigae: 원래 값으로 바꿔 복사했습니다.");
        } catch (e) {
          ui.toast("garigae: 복사하지 못했습니다. 다시 시도하세요.", true);
        }
      });
    }
  }

  root.garigaeRestore = { start };
})(globalThis);
