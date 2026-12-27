// Video counselling inside EduCRM. No outside video company is involved.
import { fill, h, icon, now, timer } from "/dom.js";
import { VideoLink, camera } from "/video-link.js";
import { on, post } from "./api.js";
import { wrapUp } from "./calls.js";
import { act, toast } from "./ui.js";

let room = null;

export async function startVideo(student, channel, name, me) {
  if (room) { toast("Finish the video call you are on first.", { bad: true }); return; }
  const out = await act(null, () => post(`/api/students/${student}/video`, { channel }), "Video link sent.");
  if (!out) return;
  const mine = await camera(me);
  const theirs = h("video", { autoplay: true, playsinline: true }), self = h("video", { autoplay: true, playsinline: true, muted: true, class: "self" });
  const status = h("p", { class: "status" }, `Waiting for ${name.split(" ")[0]} to open the link`), time = h("span", { class: "time" });
  const toggle = (kind, icons, text) => h("button", { type: "button", "aria-pressed": "true", onclick: (e) => { const track = mine.stream.getTracks().find((t) => t.kind === kind); if (!track) return; track.enabled = !track.enabled; e.currentTarget.setAttribute("aria-pressed", String(track.enabled)); } }, icon(icons), text);
  const box = h("div", { class: "video-room", role: "dialog", "aria-label": `Video call with ${name}` }, h("div", { class: "picture" }, theirs, self, status),
    h("footer", {}, h("b", {}, name), time, toggle("audio", "mic", "Mic"), toggle("video", "video", "Camera"), h("button", { type: "button", class: "danger", onclick: () => finish(true) }, icon("end"), "End")));
  document.body.append(box);
  self.srcObject = mine.stream;
  if (!mine.real) toast("No camera free, so your name card is shown instead.");
  const event = out.event;
  let began = 0, ticking;
  const link = new VideoLink({
    stream: mine.stream, starts: true, send: (note) => post(`/api/video/${event}/signal`, note, { quiet: true }).catch(() => {}),
    onstream: (s) => { theirs.srcObject = s; },
    onstate: (state) => {
      if (state === "connected" && !began) {
        began = now();
        fill(status);
        post(`/api/video/${event}/signal`, { type: "connected" }, { quiet: true }).catch(() => {});
        ticking = setInterval(() => fill(time, timer(now() - began)), 500);
      } else if (state === "failed") fill(status, "The connection dropped. Ask them to open the link again.");
    },
  });
  const off = on("video", (d) => { if (d.event_id === event) d.signal.type === "bye" ? finish(false) : link.take(d.signal); });
  room = { event };
  async function finish(tell) {
    if (!room) return;
    room = null;
    off();
    clearInterval(ticking);
    link.close();
    mine.stream.getTracks().forEach((t) => t.stop());
    box.remove();
    if (tell) await post(`/api/video/${event}/end`).catch(() => {});
    if (began) wrapUp(event, name, Math.round((now() - began) / 1000)); else toast(`${name.split(" ")[0]} did not join.`);
  }
}
