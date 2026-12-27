// The student's side of a video call. No app, no account.
import { $, fill, h, icon } from "/dom.js";
import { VideoLink, camera } from "/video-link.js";
import { open, token } from "/open.js";

const page = $("#page");
const ended = (text) => fill(page, h("div", { class: "letter" }, h("h1", {}, "The call has ended"), h("p", {}, text || "Thank you for talking to us. You can close this page.")));
async function join(name) {
  const mine = await camera("Student"), theirs = h("video", { autoplay: true, playsinline: true }), self = h("video", { autoplay: true, playsinline: true, muted: true, class: "self" }), status = h("p", { class: "status" }, `Connecting to ${name}`);
  const send = (note) => open(`/open/video/${token()}/signal`, note).catch(() => {});
  const toggle = (kind, glyph, text) => h("button", { type: "button", "aria-pressed": "true", onclick: (e) => { const t = mine.stream.getTracks().find((x) => x.kind === kind); if (t) { t.enabled = !t.enabled; e.currentTarget.setAttribute("aria-pressed", String(t.enabled)); } } }, icon(glyph), text);
  const leave = () => { live.close(); link.close(); mine.stream.getTracks().forEach((t) => t.stop()); ended(); };
  fill(page, h("div", { class: "picture" }, theirs, self, status), h("footer", {}, h("b", {}, name), toggle("audio", "mic", "Mic"), toggle("video", "video", "Camera"), h("button", { type: "button", class: "leave", onclick: () => { send({ type: "bye" }); leave(); } }, icon("end"), "Leave")));
  self.srcObject = mine.stream;
  const link = new VideoLink({ stream: mine.stream, starts: false, send, onstream: (s) => { theirs.srcObject = s; }, onstate: (s) => { if (s === "connected") fill(status); else if (s === "failed") fill(status, "The connection dropped. Reload this page to try again."); } });
  const live = new EventSource(`/open/video/${token()}/live`);
  live.addEventListener("ready", () => send({ type: "hello" }));
  live.addEventListener("signal", (e) => { const note = JSON.parse(e.data); if (note.type === "bye") leave(); else link.take(note); });
}
try {
  const d = await open(`/open/video/${token()}`);
  fill(page, h("div", { class: "letter" }, h("header", {}, h("b", {}, d.institute)), h("h1", {}, `${d.counsellor} is waiting for you`), h("p", {}, "Your browser will ask to use your camera and microphone. The call goes straight between you and the office, and it is not recorded."), h("button", { type: "button", class: "button", onclick: () => join(d.counsellor.split(" ")[0]) }, "Join the call")));
} catch (error) { ended(error.message); }
