// Start-up: trust this computer, sign in, then show the right screens for the role.
import { $, fill, h, icon, now } from "/dom.js";
import { connect, disconnect, get, hello, on, onRefusal, post, register, setToken, signedIn } from "./api.js";
import { setUpCalls } from "./calls.js";
import { holdPhone } from "./student.js";
import { act, confirmBox, dialog, field, menu, oops, toast } from "./ui.js";
import { answersView } from "./views/answers.js";
import { dayView } from "./views/day.js";
import { deskView } from "./views/desk.js";
import { setupView } from "./views/setup.js";
import { overviewView } from "./views/overview.js";
import { pipelineView } from "./views/pipeline.js";
import { securityView } from "./views/security.js";
import { studentView } from "./views/student.js";
import { teamView } from "./views/team.js";

const root = $("#app");
const VIEWS = { answers: answersView, day: dayView, pipeline: pipelineView, desk: deskView, team: teamView, overview: overviewView, setup: setupView, security: securityView, student: studentView };
const SCREENS = {
  counsellor: [["day", "My day"], ["pipeline", "Pipeline"], ["answers", "Answers"], ["desk", "Front desk"]],
  lead: [["team", "Team"], ["pipeline", "Pipeline"], ["answers", "Answers"], ["overview", "Numbers"], ["desk", "Front desk"]],
  manager: [["overview", "Overview"], ["team", "Team"], ["pipeline", "Pipeline"], ["answers", "Answers"], ["setup", "Set-up"], ["security", "Security"]],
};
const ROLE = { counsellor: "Counsellor", lead: "Team lead", manager: "Manager" };
const app = { me: null, go, openStudent, hint };
let view = null, name = "", covered = false;

// ---- the cover: a register with a label on it ------------------------------------
function cover(...label) {
  covered = true;
  document.body.classList.add("covered");
  let sheet = $("#cover");
  if (!sheet) { sheet = h("div", { id: "cover" }, h("div", { class: "brand" }, h("b", {}, "EduCRM"), h("span", {})), h("main", { class: "label" })); document.body.append(sheet); }
  fill($(".label", sheet), label);
  $("input:not([readonly])", sheet)?.focus();
  return sheet;
}
function uncover() { covered = false; $("#cover")?.remove(); document.body.classList.remove("covered"); }
const institute = (text) => { const el = $("#cover .brand span"); if (el) fill(el, text); };

async function start() {
  if (!isSecureContext || !crypto.subtle) {
    cover(h("h1", {}, "Use the secure address"), h("p", {}, "EduCRM checks each computer with a key, and browsers allow that only over https or on localhost. Open the address that starts with https."));
    return;
  }
  const setup = new URLSearchParams(location.hash.slice(1)).get("setup");
  if (setup) history.replaceState(null, "", "/");
  let info;
  try { info = await hello(); } catch (error) {
    if (error.code === "OUTSIDE_OFFICE") { location.reload(); return; }
    cover(h("h1", {}, "The office server is not answering"), h("p", {}, "Check that EduCRM is running and that this computer is on the office network."), h("button", { class: "primary", onclick: () => location.reload() }, "Try again"));
    return;
  }
  app.institute = info.institute;
  app.demoPassword = info.password; // sent in a demo only
  if (info.device.status !== "registered") { registerScreen(info, setup); return; }
  if (signedIn()) { try { await enter(); return; } catch (error) { if (["LOCKED", "FROZEN"].includes(error.code)) return; setToken(""); } }
  signInScreen(info);
}

function registerScreen(info, setup) {
  if (info.device.status === "waiting") { waitScreen(info.device.code, info.device.label); return; }
  const label = h("input", { type: "text", required: true, maxlength: 40, value: setup ? "Server PC" : "", placeholder: "For example: Counter 2" });
  cover(h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault();
    const out = await act($("#cover button"), () => register(label.value, setup || ""));
    if (!out) return;
    if (out.status === "registered") start(); else waitScreen(out.code, label.value);
  } }, h("h1", {}, setup ? "Register this computer" : "This computer is not registered"), h("p", {}, setup ? "You opened a one-time setup link from the server, so this computer can join now." : "Student data opens only on computers the manager has approved. Ask to add this one."), field("Name for this computer", label), h("button", { class: "primary large" }, setup ? "Register" : "Ask the manager")));
  institute(info.institute);
}
function waitScreen(code, label) {
  cover(h("h1", {}, "Waiting for the manager"), h("p", {}, `Read this code to the manager. They will see it beside "${label}".`), h("p", { class: "code" }, `${code.slice(0, 3)} ${code.slice(3)}`), h("p", { class: "soft" }, "This page moves on by itself."));
  institute(app.institute);
  const poll = setInterval(async () => { const info = await hello().catch(() => null); if (info && info.device.status !== "waiting") { clearInterval(poll); start(); } }, 1500);
}

function signInScreen(info, message = "") {
  const login = h("input", { type: "text", autocomplete: "username", required: true, autocapitalize: "off", spellcheck: false }), password = h("input", { type: "password", autocomplete: "current-password", required: true }), wrong = h("p", { class: "red", role: "alert" }, message);
  const send = async (button) => {
    button.disabled = true;
    try { const out = await post("/api/sign-in", { login: login.value, password: password.value }); setToken(out.token); await enter(); } catch (error) { fill(wrong, error.message); password.value = ""; password.focus(); } finally { button.disabled = false; }
  };
  cover(h("form", { class: "stack", onsubmit: (e) => { e.preventDefault(); send(e.submitter || $("#cover button.primary")); } },
    h("dl", { class: "ruled" }, h("dt", {}, h("label", { for: "login" }, "Name")), h("dd", {}, Object.assign(login, { id: "login" })), h("dt", {}, h("label", { for: "password" }, "Password")), h("dd", {}, Object.assign(password, { id: "password" })), h("dt", {}, "Computer"), h("dd", {}, h("span", {}, info.device.label), h("small", {}, icon("check", 16), "registered")), h("dt", {}, "Network"), h("dd", {}, h("span", {}, info.network))),
    wrong, h("button", { class: "primary large" }, "Open the register")),
    info.demo && info.people && h("div", { class: "demo-people" }, h("p", {}, "Demo. Open it as:"), ["counsellor", "lead", "manager"].map((role) => { const p = info.people.find((x) => x.role === role); return p && h("button", { type: "button", onclick: (e) => { login.value = p.login; password.value = info.password; send(e.currentTarget); } }, h("b", {}, p.name), h("span", {}, ROLE[role])); })));
  institute(info.institute);
}

function lockScreen() {
  if ($("#cover")) return;
  const password = h("input", { type: "password", autocomplete: "current-password", required: true, id: "password" }), wrong = h("p", { class: "red", role: "alert" });
  cover(h("form", { class: "stack", onsubmit: async (e) => { e.preventDefault(); try { await post("/api/unlock", { password: password.value }); uncover(); if (app.me) { connect(); show(true); } else start(); } catch (error) { fill(wrong, error.message); password.value = ""; } } },
    h("h1", {}, "Locked"), h("dl", { class: "ruled" }, h("dt", {}, "Name"), h("dd", {}, h("span", {}, app.me?.name || sessionStorage.getItem("name"))), h("dt", {}, h("label", { for: "password" }, "Password")), h("dd", {}, password)), wrong, h("button", { class: "primary large" }, "Unlock"), app.demoPassword && h("p", { class: "small" }, `Demo password: ${app.demoPassword}`), h("button", { type: "button", class: "link", onclick: signOut }, "Sign in as someone else")));
  institute(app.institute);
}
function pausedScreen(error) {
  cover(h("h1", {}, "Your access is paused"), h("p", {}, error?.message || "Ask your manager to resume it."), h("p", { class: "soft" }, "This page opens again by itself once the manager resumes it."), h("button", { type: "button", class: "link", onclick: signOut }, "Sign in as someone else"));
  institute(app.institute);
}
async function signOut() {
  await post("/api/sign-out").catch(() => {});
  disconnect();
  setToken("");
  location.assign("/");
}

onRefusal(["SIGN_IN", "OTHER_DEVICE"], () => { if (app.me) { disconnect(); setToken(""); location.assign("/"); } });
onRefusal(["LOCKED"], lockScreen);
onRefusal(["FROZEN"], pausedScreen);
onRefusal(["DEVICE_NOT_REGISTERED", "DEVICE_WAITING", "OUTSIDE_OFFICE"], () => { if (app.me) location.assign("/"); });

// ---- the open register -----------------------------------------------------------
async function enter() {
  app.me = await get("/api/me");
  app.institute = app.me.institute;
  sessionStorage.setItem("name", app.me.name); // for the locked screen, if this page is loaded again
  uncover();
  drawFrame();
  setUpCalls(app.me, openStudent);
  connect();
  watchdog();
  if (!location.hash) history.replaceState(null, "", `#/${SCREENS[app.me.role][0][0]}`);
  show(true);
}

function drawFrame() {
  const me = app.me;
  fill(root, h("nav", { class: "rail", "aria-label": "Screens" }, h("a", { class: "logo", href: `#/${SCREENS[me.role][0][0]}`, "aria-label": "EduCRM home" }, "EduCRM"),
    SCREENS[me.role].map(([key, text]) => h("a", { href: `#/${key}`, data: { screen: key } }, icon(key, 24), h("span", {}, text), key === "answers" && h("b", { id: "to-approve", hidden: !me.to_approve, title: "Answers to approve" }, me.to_approve))),
    h("button", { type: "button", onclick: find, title: "Find (/)" }, icon("find", 24), h("span", {}, "Find")), h("i", { class: "grow" }),
    h("p", { id: "net", hidden: true }, "Offline"),
    h("button", { type: "button", class: "me", "aria-label": `${me.name}. Menu`, onclick: (e) => menu(e.currentTarget, [
      { icon: "lock", text: "Lock the screen", act: async () => { await act(null, () => post("/api/lock")); disconnect(); lockScreen(); } },
      me.role === "counsellor" && { icon: "leads", text: me.on_duty ? "Stop giving me new leads" : "Give me new leads", act: async () => { if (await act(null, () => post(`/api/staff/${me.id}/duty`, { on: !me.on_duty }), me.on_duty ? "No new leads until you turn this back on." : "You will get new leads again.")) me.on_duty = !me.on_duty; } },
      { icon: "day", text: "Keyboard shortcuts", act: shortcuts }, me.demo && { icon: "phone", text: "Open a student's phone (demo)", act: () => holdPhone(me) }, me.demo && { icon: "website", text: "Open the college website (demo)", act: () => window.open(me.public_url, "college") },
      me.demo && me.role === "manager" && { icon: "clock", text: "Start the demo again", act: async () => { if (await confirmBox("Start the demo again?", "All synthetic students go back to the beginning. This signs everyone out.", "Start again")) { toast("Loading fresh demo data. This takes a few seconds."); act(null, () => post("/api/demo/reset")); } } }, // then every screen is told to sign in again
      { icon: "out", text: "Sign out", act: signOut }]) }, h("b", {}, me.name.split(" ").map((w) => w[0]).join("").slice(0, 2)), h("span", {}, me.name.split(" ")[0]), h("small", {}, ROLE[me.role]))),
    h("main", { id: "view" }), h("div", { id: "watermark", "aria-hidden": "true" }));
  watermark();
}

// The name, computer and time sit faintly over every screen, so a photo can be traced.
function watermark() {
  const me = app.me, canvas = Object.assign(document.createElement("canvas"), { width: 420, height: 190 }), c = canvas.getContext("2d");
  c.translate(210, 95);
  c.rotate(-0.32);
  c.fillStyle = "rgba(26,39,96,.045)";
  c.font = "600 17px Anek, sans-serif";
  c.textAlign = "center";
  c.fillText(`${me.name}, ${me.device}`, 0, -4);
  c.fillText(new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }).format(now()), 0, 20);
  $("#watermark").style.backgroundImage = `url(${canvas.toDataURL()})`;
}

function go(screen, detail, replace = false) {
  const hash = `#/${screen}${detail ? `/${detail}` : ""}`;
  if (replace) { history.replaceState(null, "", hash); show(); } else location.hash = hash;
}
function openStudent(id) { go(app.me.role === "counsellor" ? "day" : "student", id); }

function show(fresh = false) {
  if (!app.me) return;
  const [, screen = "", detail = ""] = location.hash.split("/"), wanted = VIEWS[screen] ? screen : SCREENS[app.me.role][0][0], arg = /^\d+$/.test(detail) ? Number(detail) : detail || undefined;
  if (wanted === name && view?.change && !fresh) view.change(arg);
  else {
    view?.leave();
    name = wanted;
    view = VIEWS[wanted](app, arg);
    fill($("#view"), view.root);
  }
  for (const a of document.querySelectorAll(".rail a[data-screen]")) a.toggleAttribute("aria-current", a.dataset.screen === wanted);
  document.title = `${SCREENS[app.me.role].find(([k]) => k === wanted)?.[1] || "Student"} | EduCRM`;
}
addEventListener("hashchange", () => { if (location.hash.startsWith("#setup=")) location.reload(); else show(); }); // a setup link opened in this very tab

// ---- find -----------------------------------------------------------------------------
function find() {
  if ($("dialog[open]")) return;
  const input = h("input", { type: "text", class: "big", placeholder: "Name, or a full number the student tells you", autocomplete: "off", spellcheck: false, "aria-label": "Find a student" }), list = h("ul", { class: "found" });
  let wait;
  const box = dialog("Find a student", h("div", { class: "stack" }, input, list), { wide: true });
  const look = async () => {
    const q = input.value.trim();
    if (q.length < 2) { fill(list); return; }
    const out = await post("/api/find", { q }).catch((error) => { oops(error); return null; });
    if (!out || q !== input.value.trim()) return;
    fill(list, out.found.length ? out.found.map((s) => h("li", {}, h("button", { type: "button", disabled: !s.yours, onclick: () => { box.close(); openStudent(s.id); } }, h("b", {}, s.name), h("span", {}, s.programme || "No programme"), h("span", {}, s.city), h("span", {}, s.yours ? app.me.stages[s.stage] : `With ${s.owner || "nobody yet"}`)))) : h("li", { class: "soft" }, out.by_contact ? "No student uses that number or address." : "No match on your list. Try the full number."));
  };
  input.addEventListener("input", () => { clearTimeout(wait); wait = setTimeout(look, 160); });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("button:not(:disabled)", list)?.click(); } });
  input.focus();
}
function shortcuts() {
  dialog("Keyboard shortcuts", h("dl", { class: "keys" }, [["/", "Find a student"], ["N", "Next student in My day"], ["P", "Previous student"], ["C", "Call this student"], ["R", "Go to the message box"], ["Ctrl + Enter", "Send"], ["Alt + arrow", "Move a card in the pipeline"]].flatMap(([k, t]) => [h("dt", {}, h("kbd", {}, k)), h("dd", {}, t)])));
}
addEventListener("keydown", (e) => {
  if (!app.me || covered || e.ctrlKey || e.metaKey || e.altKey || $("dialog[open]") || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName)) return;
  if (e.key === "/") { e.preventDefault(); find(); } else if (e.key === "?") shortcuts(); else if (view?.keys?.[e.key.toLowerCase()]) { e.preventDefault(); view.keys[e.key.toLowerCase()](); }
});

// ---- notices and small protections --------------------------------------------------------
function hint(n) {
  if (n.created || n.why === "assigned") toast("A new student is on your list.", { open: () => openStudent(n.id) });
}
let watching = false;
function watchdog() {
  if (watching) return;
  watching = true;
  setInterval(watermark, 60000);
  on("frozen", () => { post("/api/lock").catch(() => {}); pausedScreen(); });
  on("resumed", () => location.reload());
  on("removed", () => { setToken(""); location.assign("/"); }); // this computer or account was shut out
  on("answers", (n) => { const mark = $("#to-approve"); if (mark && app.me.role !== "counsellor") { mark.hidden = !n.to_approve; fill(mark, n.to_approve); } });
  on("online", (up) => { const el = $("#net"); if (el) el.hidden = up; });
  // Long passages cannot be copied out; a word or a name can.
  document.addEventListener("copy", (e) => {
    const field = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName), text = String(getSelection());
    if (!field && text.length > 80) { e.preventDefault(); e.clipboardData?.setData("text/plain", ""); toast("Long copies are switched off, so student data stays here.", { bad: true }); }
  });
}
start();
