// A phone that scanned the demo's code. It shows the college website and the student's phone, and passes
// their requests to the EduCRM that runs in the tab where the code is.
import { $, fill, h } from "../student/dom.js";
import { Room, toBytes, toText } from "../relay.js";

const [, relay, secret] = location.hash.match(/^#([0-2])([\w-]{20})$/) || [];
const me = toText(crypto.getRandomValues(new Uint8Array(6))), student = new URL("../student", location.href).href;
const PAGES = { website: "College website", phone: "Your phone", home: "Open EduCRM" };
const main = $("main"), nav = $("nav"), frames = {}, memories = {}, open = new Map();
let room = null, last = 0, heardAt = 0, holder = "Aarav Sharma";

// ---- to and from the demo page -------------------------------------------------------
const say = (note) => room?.send("desk", { from: me, ...note });
function state(text, on = false) { fill($("#state"), text); $("#state").classList.toggle("on", on); }
function hear({ t, id, status, b }) {
  heardAt = Date.now();
  state("Connected to the demo page", true);
  if (t === "hi") { welcome(); return; }
  const one = open.get(id);
  if (!one) return;
  if (t === "start") { if (!one.started) one.on.start(status, { "content-type": "text/event-stream" }); one.started = true; }
  else if (t === "piece") one.on.piece(toBytes(b));
  else {
    open.delete(id);
    clearTimeout(one.again);
    if (t === "whole") { one.on.start(status, {}); if (b) one.on.piece(toBytes(b)); }
    one.on.done();
  }
}
function ask(from, { method, target, body }, on, door = "public") {
  const id = (last += 1), one = { from, on, live: target.endsWith("/live"), note: { t: "ask", id, door, method, target, body } };
  open.set(id, one);
  say(one.note);
  const again = (tries) => { // a note can be lost while a phone changes networks: ask once more, then give up
    one.again = setTimeout(() => { if (!open.has(id)) return; if (tries) { say(one.note); again(tries - 1); } else { open.delete(id); on.failed(); } }, 7000);
  };
  if (!one.live) again(2);
  return () => { if (open.delete(id)) { clearTimeout(one.again); say({ t: "stop", id }); } };
}
function resume(on) { // the connection came back: follow every live page again, so nothing said meanwhile is missed
  if (!on) { state("Connecting again"); return; }
  say({ t: "hi" });
  for (const [id, one] of [...open]) if (one.live) { open.delete(id); one.note.id = last += 1; open.set(one.note.id, one); say(one.note); }
}

// ---- what the screens may use (see frame.js) --------------------------------------------
window.educrm = {
  ask,
  gone(from) { for (const [id, one] of open) if (one.from === from) { open.delete(id); clearTimeout(one.again); say({ t: "stop", id }); } },
  memory: (from) => {
    const kept = (memories[from] ??= {});
    return { getItem: (key) => kept[key] ?? null, setItem(key, value) { kept[key] = String(value); }, removeItem(key) { delete kept[key]; } };
  },
  show(address) { // an address on the public door
    if (!address.startsWith(student)) return false;
    const [, kind = "", rest = ""] = address.slice(student.length).match(/^\/?(\w*)[/#]?(.*)$/);
    if (kind === "phone") { holder = decodeURIComponent(rest); frames.phone?.remove(); delete frames.phone; show("phone"); }
    else if (kind) link(kind, rest);
    else show("website");
    return true;
  },
};

// ---- pages ------------------------------------------------------------------------------------
const frame = (name, title, src) => h("iframe", { name, title, src });
function link(kind, rest) { // a private link
  const back = h("div", { class: "back" }, h("button", { type: "button", onclick: () => back.remove() }, "‹ Back"));
  if (kind === "v") back.append(h("div", { class: "start" }, h("h1", {}, "Join from the demo page"), h("p", {}, "Picture and sound go straight between two browsers, and this demo cannot carry them between networks. Open the same link on the student's phone beside the office screens.")));
  else back.append(h("div", {}, frame("browser", "A private link", `../student/${{ c: "consent", d: "copy" }[kind]}.html?link=${encodeURIComponent(rest)}`)));
  main.append(back);
}
async function show(name) {
  $(".start")?.remove();
  $(".back", main)?.remove();
  nav.hidden = false;
  for (const tab of nav.children) tab.setAttribute("aria-current", String(tab.dataset.name === name));
  if (name === "home") { // knock again every time
    const { text } = await new Promise((resolve) => {
      let text = "";
      ask("home", { method: "GET", target: "/" }, { start() {}, piece(bytes) { text += new TextDecoder().decode(bytes); }, done() { resolve({ text }); }, failed() { resolve({ text: "" }); } }, "home");
    });
    frames.home ??= main.appendChild(h("iframe", { name: "home", title: "EduCRM, opened from this phone" }));
    frames.home.srcdoc = text;
    $(".note")?.remove();
    main.append(h("p", { class: "note" }, "Your phone is outside the office, so nothing opens. The manager's Security page shows that somebody tried."));
  } else {
    $(".note")?.remove();
    frames[name] ??= main.appendChild(frame(name, PAGES[name], name === "website" ? "../student/college.html#ask" : `../student/phone.html#${encodeURIComponent(holder)}`));
  }
  for (const [key, el] of Object.entries(frames)) el.classList.toggle("away", key !== name);
}
function welcome() {
  if ($(".start") || !nav.hidden) return;
  fill(nav, Object.entries(PAGES).map(([name, title]) => h("button", { type: "button", data: { name }, onclick: () => show(name) }, title)));
  const choice = (name, title, text) => h("button", { type: "button", onclick: () => show(name) }, h("b", {}, title), h("span", {}, text));
  fill(main, h("div", { class: "start" }, h("h1", {}, "This is a student's phone now"), h("p", {}, "Send something, and watch it arrive in EduCRM on the screen where you found the code."),
    choice("website", "Ask the college a question", "Fill in the form on the college website. Then open your own phone to see the reply."),
    choice("phone", "Write as Aarav, a student", "WhatsApp, SMS or email. If Priya calls him, this phone rings."),
    choice("home", "Try to open EduCRM itself", "This phone is outside the office."),
    h("p", { class: "soft" }, "Everyone here is invented. Please use an invented name and number too.")));
}
function lost(title, text) {
  state("Not connected");
  nav.hidden = true;
  fill(main, h("div", { class: "start" }, h("h1", {}, title), h("p", {}, text), h("p", {}, h("a", { href: "../" }, "Open the demo on this device instead"))));
}

// ---- start --------------------------------------------------------------------------------------
if (!secret) lost("Scan the code again", "This address is missing its key. It comes from the code on the demo page.");
else {
  try {
    room = await Room.open(toBytes(secret), Number(relay), hear, (on) => { if (room) resume(on); });
    room.follow(me);
    say({ t: "hi" });
    const again = setInterval(() => { if (heardAt) clearInterval(again); else say({ t: "hi" }); }, 1500);
    setTimeout(() => { if (!heardAt) { clearInterval(again); lost("The demo page did not answer", "It may have been closed or reloaded. Ask for a fresh code, and scan that."); } }, 15000);
    setInterval(() => { if (!heardAt) return; if (Date.now() - heardAt > 45000) state("The demo page is not answering"); say({ t: "here" }); }, 15000);
    addEventListener("pagehide", () => say({ t: "bye" }));
  } catch { lost("No connection", "This network does not let the phone reach the demo. Try mobile data instead of Wi-Fi."); }
}
