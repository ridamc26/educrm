// Demo only: hold a synthetic student's phone. Everything sent from here reaches the
// office through the same signed webhooks that WhatsApp and the phone company use.
import { $, clock, dayName, fill, h, icon, now, timer } from "/dom.js";
import { open } from "/open.js";

const APPS = [["whatsapp", "WhatsApp"], ["sms", "SMS"], ["email", "Email"], ["call", "Phone"]];
const page = $("#page");
const { people, institute } = await open("/phone/people");
let who = people.find((p) => p.name === decodeURIComponent(location.hash.slice(1))) || people[0], app = "whatsapp", data = null, live = null, answered = 0, ticking = null;
const seen = {};

const list = h("nav", { class: "people", "aria-label": "Whose phone" }), pick = h("select", { onchange: () => hold(people[pick.selectedIndex]) }, people.map((p) => h("option", {}, `${p.name}: ${p.about}`))), screen = h("section", { class: "screen" }), ring = h("div", { class: "ring", hidden: true });
fill(page, h("aside", {}, h("h1", {}, "Whose phone are you holding?"), h("p", {}, "These people are invented. Write or call as them, and watch it arrive in the office."), list), h("label", { class: "pick" }, "Phone of", pick), h("div", { class: "phone" }, screen, ring));

function drawPeople() {
  pick.selectedIndex = people.indexOf(who);
  fill(list, people.map((p) => h("button", { type: "button", "aria-current": p === who ? "true" : null, onclick: () => hold(p) }, h("b", {}, p.name), h("span", {}, p.about))));
}
function links(text) { // our own private links open in a new tab
  return text.split(/(https?:\/\/\S+)/).map((part) => (/^https?:/.test(part) && new URL(part).origin === location.origin ? h("a", { href: part, target: "_blank", rel: "opener" }, part.includes("/v/") ? "Join the video call" : part.includes("/c/") ? "Open the permission page" : part.includes("/d/") ? "Open your data" : part) : part));
}
function draw() {
  const mail = app === "email", mine = data.messages.filter((m) => m.channel === app);
  const count = (key) => data.messages.filter((m) => m.channel === key && !m.mine).length, id = (key) => `${key}:${who.phone}`;
  for (const [key] of APPS) seen[id(key)] ??= count(key); // whatever was there when the phone was picked up
  seen[id(app)] = count(app);
  const waiting = (key) => count(key) > seen[id(key)];
  const tabs = h("nav", { class: "apps", "aria-label": "Apps" }, APPS.map(([key, name]) => h("button", { type: "button", "aria-current": key === app ? "page" : null, onclick: () => { app = key; draw(); } }, icon(key === "sms" ? "sms" : key, 22), h("span", {}, name), waiting(key) && h("i", {}))));
  let body;
  if (app === "call") {
    body = h("div", { class: "dial" }, h("p", {}, data.talking ? "On a call with" : "Admissions office"), h("h2", {}, institute), data.talking ? [h("p", { class: "time" }), h("button", { type: "button", class: "red", onclick: () => call("end") }, icon("end", 26), "End call")] : [h("p", { class: "soft" }, data.ringing ? "Ringing" : "You see the institute's number. The office never sees yours."), h("button", { type: "button", class: "green", disabled: Boolean(data.ringing), onclick: () => call("dial") }, icon("call", 26), "Call")]);
  } else {
    let last = "";
    const chat = h("ol", { class: mail ? "mails" : "chat" }, mine.map((m) => { const d = dayName(m.at), first = d !== last; last = d; return [first && h("li", { class: "day" }, d), h("li", { class: m.mine ? "mine" : "" }, mail && m.subject && h("b", {}, m.subject), h("span", {}, links(m.text)), h("time", {}, clock(m.at)))]; }), !mine.length && h("li", { class: "day" }, "No messages yet"));
    const words = h("textarea", { rows: mail ? 3 : 1, placeholder: mail ? "Write an email" : "Message", "aria-label": "Message", onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !mail) { e.preventDefault(); send(); } } }), wrong = h("p", { class: "wrong" });
    const send = async () => { const text = words.value.trim(); if (!text) return; words.value = ""; try { await open("/phone/write", { phone: who.phone, channel: app, text, subject: mail ? "Question about admission" : "" }); await load(); } catch (error) { words.value = text; fill(wrong, error.message); } };
    body = [chat, wrong, h("div", { class: "write" }, words, h("button", { type: "button", onclick: send }, "Send"))];
    requestAnimationFrame(() => { chat.scrollTop = chat.scrollHeight; $(".write textarea")?.focus({ preventScroll: true }); });
  }
  fill(screen, h("header", {}, h("time", {}, clock(now())), h("div", {}, h("b", {}, app === "call" ? "Phone" : institute), h("span", {}, `${who.name}'s phone`))), h("div", { class: `app ${app}` }, body), tabs);
  drawCall();
}
function drawCall() {
  clearInterval(ticking);
  const incoming = data.ringing && data.incoming;
  ring.hidden = !incoming;
  if (incoming) fill(ring, h("p", {}, "Incoming call"), h("h2", {}, institute), h("p", {}, "080 4710 0000"), h("div", {}, h("button", { type: "button", class: "red", onclick: () => call("end") }, icon("end", 28), "Decline"), h("button", { type: "button", class: "green", onclick: () => call("answer") }, icon("call", 28), "Answer")));
  if (data.talking) { answered ||= now(); if (app !== "call") { app = "call"; draw(); return; } const el = $(".dial .time"); const tick = () => el && fill(el, timer(now() - answered)); tick(); ticking = setInterval(tick, 500); } else answered = 0;
}
async function call(step) { try { data = { ...(await open("/phone/call", { phone: who.phone, step })) }; if (step === "dial") app = "call"; draw(); } catch { load(); } }
async function load() {
  const holder = who;
  const next = await open("/phone/history", { phone: who.phone }).catch(() => null);
  if (!next || holder !== who) return;
  data = next;
  draw();
}
function hold(person) {
  who = person;
  data = null;
  history.replaceState(null, "", `#${encodeURIComponent(person.name)}`);
  drawPeople();
  live?.close();
  live = new EventSource(`/phone/${person.phone.slice(1)}/live`);
  live.addEventListener("message", async (e) => { const { channel } = JSON.parse(e.data); if (channel && channel !== app && app !== "call") app = channel; await load(); });
  live.addEventListener("call", load);
  live.addEventListener("ready", load);
}
hold(who);
