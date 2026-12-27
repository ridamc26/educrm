// The online demo: several people's screens side by side, all served by the EduCRM inside this tab.
import { $, fill, h } from "./office/dom.js";
import { prove, thisDevice } from "./office/js/device.js";
import { Phones } from "./phones.js";
import { drawing } from "./qr.js";

const SCREENS = { priya: ["Priya", "counsellor"], kavita: ["Kavita", "team lead"], meera: ["Meera", "manager"], website: ["College website"], home: ["From home"] };
const GUIDE = [
  { show: "priya", say: "Numbers stay hidden.", text: "Aarav is waiting for an answer. His number and email are under black bars, for Priya, her team lead and the manager.", at: "#/day" },
  { show: "priya", say: "One timeline.", text: "Send this message on Aarav's phone. It reaches Priya at once, with his second number blacked out.", type: ["phone", "Is there wifi in the hostel? My other number is 55555 02020"], button: "Type it on his phone" },
  { show: "priya", say: "Open questions are named.", text: "Click “Write a reply”, then “Send”. It lands on Aarav's phone. The yellow strip names the question with no approved answer yet." },
  { show: "priya", say: "No personal phones.", text: "Let Priya send her own number, then press Send. EduCRM stops it, in words or in Hindi too.", type: ["priya", "Message me on 98765 43210"], button: "Type it for Priya" },
  { show: "priya", say: "Calls without a number.", text: "Click “Call”, answer on Aarav's phone, end the call, then tap how it went and “Save”." },
  { show: "kavita", say: "One answer for everybody.", text: "Kavita leads the team. She approves an answer once, here, and from then on every draft can use it.", at: "#/answers" },
  { show: "home", say: "Only in the office.", text: "This is the same program, asked from a home connection. It is refused, and the manager gets an alert." },
  { show: "meera", say: "Break in.", text: "Click “Run the break-in test”. Twenty attacks run against this copy, now.", at: "#/security/test" },
  { show: "meera", say: "A computer is lost.", text: "Choose “PG counter 1”, then “Show who was affected”. The report to the authorities is drafted, and one click shuts that computer out.", at: "#/security/lost" },
  { show: "priya", say: "Now use your own phone.", text: "Scan the code with its camera. Ask the college a question, and watch it reach Priya. Then try to open EduCRM from it.", real: true },
];

const nav = $("nav"), loading = $("#loading"), main = $("main"), guide = $("#guide"), screens = $("#screens"), hand = $("#phone");
const oneAtATime = () => matchMedia("(max-width: 1080px)").matches; // the phone has a tab of its own then
const frames = {}, memories = {}, waiting = new Map(), student = new URL("student", location.href).href;
let worker, people = [], password = "", last = 0, step = 0, shown = "";
document.body.classList.add("loading");

// ---- the server in this tab ------------------------------------------------------
const doorOf = (from) => (from === "home" ? "home" : SCREENS[from]?.[1] || from === "page" ? "office" : "public");
function ask(from, { method, target, headers, body }, on, door = doorOf(from)) {
  const id = ++last;
  waiting.set(id, { from, on });
  worker.postMessage({ id, door, method, target, headers, body });
  return () => { if (waiting.delete(id)) worker.postMessage({ stop: id }); };
}
function hear({ data }) {
  if (data.loaded !== undefined) progress(data.loaded);
  else if (data.stage) { progress(1); fill($("#stage"), data.stage); } else if (data.ready) open(data.ready).catch(fail);
  else if (data.id === undefined) fail(new Error(data.failed));
  else {
    const on = waiting.get(data.id)?.on;
    if (!on) return;
    if (data.status) on.start(data.status, data.headers); else if (data.piece) on.piece(data.piece); else { waiting.delete(data.id); if (data.failed) on.failed(); else on.done(); }
  }
}
const whole = (from, method, target, headers = {}, body = "") => new Promise((resolve, reject) => {
  let status, text = "";
  const words = new TextDecoder();
  ask(from, { method, target, headers, body }, { start(s) { status = s; }, piece(bytes) { text += words.decode(bytes, { stream: true }); }, done() { resolve({ status, text }); }, failed() { reject(new Error("No answer")); } });
});

// ---- what the screens may use (see frame.js) ---------------------------------------
window.educrm = {
  ask,
  gone(from) { for (const [id, w] of waiting) if (w.from === from) { waiting.delete(id); worker.postMessage({ stop: id }); } },
  memory: (from) => {
    const kept = (memories[from] ??= {});
    return { getItem: (key) => kept[key] ?? null, setItem(key, value) { kept[key] = String(value); }, removeItem(key) { delete kept[key]; } };
  },
  show(address) { // an address on the public door: the phone, the college website or a student's private link
    if (!address.startsWith(student)) return false;
    const [, kind = "", rest = ""] = address.slice(student.length).match(/^\/?(\w*)[/#]?(.*)$/);
    if (kind === "phone") holdPhone(decodeURIComponent(rest));
    else if (kind) browse({ c: "consent", d: "copy", v: "video" }[kind], rest);
    else show("website");
    return true;
  },
};

// ---- screens ---------------------------------------------------------------------------
const frame = (name, title, src) => h("iframe", { name, title, src, allow: "camera; microphone" });

async function signIn(name) {
  const body = JSON.stringify({ login: name, password }), target = "/api/sign-in";
  const { text } = await whole("page", "POST", target, { "content-type": "application/json", "x-educrm-proof": await prove("POST", target, body, "", Date.now()) }, body);
  window.educrm.memory(name).setItem("session", JSON.parse(text).token);
}
async function show(name, at = "") {
  document.body.classList.toggle("phone", name === "phone");
  shown = name;
  for (const tab of nav.children) {
    tab.setAttribute("aria-current", String(tab.dataset.name === name));
    if (tab.dataset.name === name) tab.scrollIntoView({ block: "nearest", inline: "center" });
  }
  if (name === "phone") return;
  if (name === "home") { // ask again every time, as pressing reload at home would
    const { text } = await whole("home", "GET", "/");
    frames.home ??= screens.appendChild(h("iframe", { name: "home", title: "EduCRM opened from home" }));
    frames.home.srcdoc = text;
  } else if (!frames[name]) {
    const [title, role] = SCREENS[name], el = (frames[name] = screens.appendChild(frame(name, role ? `${title}, ${role}` : title)));
    if (role) await signIn(name);
    if (role) { el.classList.add("desk"); fit(); } // an office screen is made for a computer
    el.src = role ? `office/index.html${at}` : "student/college.html";
  } else if (at) frames[name].contentWindow.location.hash = at;
  for (const [key, el] of Object.entries(frames)) if (key in SCREENS) el.classList.toggle("away", key !== shown);
}
function fit() { // show a whole office screen in a small window, only smaller
  const { clientWidth: wide, clientHeight: tall } = screens, scale = Math.min(1, wide / (wide < 660 ? 500 : 660), Math.max(0.8, tall / 660));
  screens.style.setProperty("--scale", scale || 1);
}
new ResizeObserver(fit).observe(screens);
function holdPhone(name) {
  $(".browser", hand)?.remove();
  frames.phone?.remove();
  frames.phone = hand.appendChild(frame("phone", "The student's phone", `student/phone.html#${encodeURIComponent(name)}`));
  if (oneAtATime()) show("phone");
}
function browse(page, link) { // a private link, opened on the student's phone
  $(".browser", hand)?.remove();
  const box = h("div", { class: "browser" }, h("button", { type: "button", onclick: () => box.remove() }, "‹ Back to the phone"), h("div", {}, frame("browser", "The student's browser", `student/${page}.html?link=${encodeURIComponent(link)}`)));
  hand.append(box);
}

// ---- real phones (see phones.js) ----------------------------------------------------------
let phones = null, card = null;
async function real() {
  if (oneAtATime()) show("phone");
  if (card) return;
  const place = h("div", { class: "code" }, h("p", {}, "Making a code")), said = h("p", { class: "said", role: "status" }), copy = h("button", { type: "button", hidden: true, onclick: async () => { await navigator.clipboard.writeText(phones.address); fill(copy, "Copied"); } }, "Copy the link");
  const stop = h("button", { type: "button", hidden: true, onclick: () => { phones.stop(); phones = null; card.remove(); card = null; } }, "Disconnect all phones");
  const draw = () => fill(said, phones?.count ? `${phones.count === 1 ? "1 phone has" : `${phones.count} phones have`} joined` : "Waiting for a phone");
  card = h("div", { class: "share" }, h("h2", {}, "Use a real phone"), h("p", {}, "Point a phone's camera at this code. It becomes a student's phone, and what you send arrives here."), place, said,
    h("div", { class: "row" }, copy, stop, h("button", { type: "button", onclick: () => { card.remove(); card = null; } }, "Back to the phone here")),
    h("p", { class: "soft" }, "Messages cross a public relay, sealed with a key that only this code holds. A joined phone can do what a student can. It cannot open the office screens."));
  $("aside").append(card);
  try {
    if (!phones) { const made = new Phones(ask, () => draw()); await made.open(); phones = made; }
    const code = h("button", { type: "button", title: "Show it larger", onclick: () => large() }, drawing(phones.address, "The code to scan"));
    fill(place, code);
    copy.hidden = stop.hidden = false;
    draw();
  } catch { fill(place, h("p", {}, "This network does not let the demo make a code. Use the phone here instead.")); }
}
function large() { // for a shared screen: everyone in the meeting can scan it
  const box = h("div", { class: "large", onclick: () => box.remove() }, drawing(phones.address, "The code to scan"), h("p", {}, h("b", {}, "Scan this with your phone's camera."), " Your phone becomes a student's phone."), h("button", { type: "button" }, "Close"));
  document.body.append(box);
  $("button", box).focus();
}
$("#real").onclick = real;

// ---- the guide --------------------------------------------------------------------------
function type([name, text]) {
  if (name === "phone" ? oneAtATime() : shown !== name) show(name);
  const page = frames[name].contentWindow, box = page.document.querySelector("textarea[aria-label=Message]");
  if (!box) return;
  frames[name].focus();
  box.focus();
  box.value = text;
  box.dispatchEvent(new page.Event("input", { bubbles: true }));
}
function draw() {
  const { say, text, button, type: words, show: name, at, real: code } = GUIDE[step];
  const go = (by) => { step += by; draw(); };
  fill(guide, h("p", {}, h("span", {}, `${step + 1} of ${GUIDE.length}`), h("b", {}, say), ` ${text}`),
    words && h("button", { type: "button", onclick: () => type(words) }, button),
    step > 0 && h("button", { type: "button", onclick: () => go(-1) }, "Back"),
    step < GUIDE.length - 1 ? h("button", { type: "button", class: "next", onclick: () => go(1) }, "Next") : h("button", { type: "button", class: "next", onclick: () => { guide.hidden = true; } }, "Done"),
    h("button", { type: "button", class: "plain", onclick: () => { guide.hidden = true; } }, "Hide"));
  const shown = show(name, at);
  if (code) real();
  return shown;
}
$("#again").onclick = () => { guide.hidden = !guide.hidden; };

// ---- start --------------------------------------------------------------------------------
function progress(part) {
  $(".bar i").style.width = `${part * 100}%`;
  $(".bar").setAttribute("aria-valuenow", Math.round(part * 100));
  if (part < 1) fill($("#stage"), `Loading, ${Math.round(part * 100)}%`);
}
function fail(error) {
  console.error(error);
  loading.classList.add("failed");
  fill($("h1", loading), "The demo could not start here");
  fill($("#stage"), `Try a current Chrome, Edge, Firefox or Safari on a computer. The reason given: ${error.message}`);
}
async function open(setup) {
  const { publicKey } = await thisDevice(), json = { "content-type": "application/json" };
  await whole("page", "POST", "/api/device/register", json, JSON.stringify({ public_key: publicKey, label: "Office PC", browser: "This browser", setup }));
  const hello = JSON.parse((await whole("page", "POST", "/api/hello", json, JSON.stringify({ public_key: publicKey }))).text);
  ({ people, password } = hello);
  if (!people) throw new Error("this browser would not keep a key");
  fill(nav, Object.entries(SCREENS).map(([name, [title, role]]) => h("button", { type: "button", data: { name }, onclick: () => show(name) }, title, role && h("small", {}, `, ${role}`))),
    h("button", { type: "button", class: "hold", data: { name: "phone" }, onclick: () => show("phone") }, "Student's phone"));
  main.hidden = guide.hidden = false;
  holdPhone("Aarav Sharma");
  await draw();
  document.body.classList.remove("loading");
  loading.remove();
}
if (!window.Worker || !window.WebAssembly || !window.crypto?.subtle) fail(new Error("this browser is too old, or the page is not on https"));
else {
  worker = new Worker(new URL("worker.js", import.meta.url), { type: "module" });
  worker.onmessage = hear;
  worker.onerror = (e) => fail(new Error(e.message || "a file did not load"));
  worker.postMessage({ start: student });
}
