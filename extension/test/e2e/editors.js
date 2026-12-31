// AI 챗봇들이 쓰는 편집기 라이브러리로 입력창을 만든다.
// 보낼 때는 화면이 아니라 편집기의 내부 상태를 읽는다. 화면만 가려지고 상태에 원문이 남는 실패를 잡기 위해서다.
import { registerPlainText } from "@lexical/plain-text";
import { $getRoot, COMMAND_PRIORITY_HIGH, KEY_ENTER_COMMAND, createEditor } from "lexical";
import { baseKeymap, chainCommands, exitCode, toggleMark } from "prosemirror-commands";
import { keymap } from "prosemirror-keymap";
import { schema } from "prosemirror-schema-basic";
import { EditorState } from "prosemirror-state";
import { EditorView } from "prosemirror-view";
import Quill from "quill";

const kind = new URLSearchParams(location.search).get("editor");
const host = document.getElementById("editor");
window.sent = [];
let getText;
let clear;

function send() {
  window.sent.push(getText());
  clear();
}

const onEnter = (el) =>
  el.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  });

if (kind === "textarea") {
  const el = document.createElement("textarea");
  host.replaceWith(el);
  el.id = "editor";
  getText = () => el.value;
  clear = () => (el.value = "");
  onEnter(el);
} else if (kind === "plain") {
  host.contentEditable = "true";
  getText = () => host.innerText;
  clear = () => (host.textContent = "");
  onEnter(host);
} else if (kind === "prosemirror") {
  const br = schema.nodes.hard_break;
  const newline = chainCommands(exitCode, (state, dispatch) => {
    dispatch(state.tr.replaceSelectionWith(br.create()).scrollIntoView());
    return true;
  });
  const view = new EditorView(host, {
    state: EditorState.create({
      schema,
      plugins: [keymap({ Enter: () => (send(), true), "Shift-Enter": newline, "Mod-b": toggleMark(schema.marks.strong) }), keymap(baseKeymap)],
    }),
  });
  getText = () => view.state.doc.textBetween(0, view.state.doc.content.size, "\n", "\n");
  clear = () => view.updateState(EditorState.create({ schema, plugins: view.state.plugins }));
} else if (kind === "quill") {
  const quill = new Quill(host, {
    modules: {
      toolbar: false,
      keyboard: { bindings: { send: { key: "Enter", shiftKey: false, handler: () => (send(), false) } } },
    },
  });
  getText = () => quill.getText().replace(/\n$/, "");
  clear = () => quill.setText("");
} else if (kind === "lexical") {
  host.contentEditable = "true";
  const editor = createEditor({ onError: (e) => { throw e; } });
  editor.setRootElement(host);
  registerPlainText(editor);
  editor.registerCommand(
    KEY_ENTER_COMMAND,
    (e) => {
      if (e && e.shiftKey) return false;
      if (e) e.preventDefault();
      send();
      return true;
    },
    COMMAND_PRIORITY_HIGH
  );
  getText = () => editor.getEditorState().read(() => $getRoot().getTextContent());
  clear = () => editor.update(() => $getRoot().clear());
}

window.getText = () => getText();
document.getElementById("send").addEventListener("click", send);
document.getElementById("other").addEventListener("click", () => (window.otherClicked = true));
