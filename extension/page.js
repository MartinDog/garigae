// 사이트와 같은 세계에서 도는 유일한 스크립트. 파일을 고르는 길을 content.js가 볼 수 있는 곳으로 모은다.
// 설정이나 민감정보는 다루지 않는다. 사이트의 스크립트가 여기 있는 것을 읽거나 바꿀 수 있기 때문이다.
(() => {
  "use strict";
  // 사이트는 흔히 화면에 붙이지 않은 <input type="file">을 만들어 누른다. 그러면 파일을 골라도
  // 이벤트가 window까지 오지 않는다. 보이지 않게 붙여 두면 content.js가 먼저 받는다.
  for (const name of ["click", "showPicker"]) {
    const original = HTMLInputElement.prototype[name] || HTMLElement.prototype[name];
    if (!original) continue;
    HTMLInputElement.prototype[name] = {
      [name](...args) {
        if (this.type === "file" && !this.isConnected && document.documentElement) {
          this.hidden = true;
          document.documentElement.append(this);
        }
        return original.apply(this, args);
      },
    }[name];
  }
  // 이벤트 없이 파일을 넘겨주는 API. 없으면 사이트는 <input type="file">을 쓴다.
  delete window.showOpenFilePicker;
  delete window.showDirectoryPicker;
})();
