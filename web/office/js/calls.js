// The call bar. It follows you across screens and never shows a number.
import { $, fill, h, icon, length, now, timer } from "/dom.js";
import { get, on, post } from "./api.js";
import { act, nextTimes, oops } from "./ui.js";

let current = null, ticking = null, me = null, openStudent = () => {};
const place = () => $("#calls");

export function setUpCalls(person, open) {
  me = person;
  openStudent = open;
  current = null;
  draw();
  on("ringing", ({ event_id }) => show(event_id, true));
  on("call", ({ event_id, state, staff_id }) => {
    if (!current || current.event !== event_id) return;
    if (state === "answered" && staff_id && staff_id !== me.id) { current = null; draw(); return; } // a colleague took it
    show(event_id);
  });
  if (person.on_call) show(person.on_call);
}

async function show(event, incoming = false) {
  try {
    const call = await get(`/api/calls/${event}`, { quiet: true });
    if (current && current.event !== event && current.status !== "done" && incoming) return; // already busy
    current = { ...call, event };
    if (call.status === "missed" && call.direction === "in") current = null;
    if (call.status === "failed") { current = null; oops(new Error("The call did not connect. Check your desk phone and try again.")); }
    draw();
  } catch { if (current?.event === event) { current = null; draw(); } }
}

export async function startCall(student, button) {
  const out = await act(button, () => post(`/api/students/${student}/call`));
  if (out) show(out.event);
}
export async function wrapUp(event, name, seconds) { current = { event, name, status: "done", direction: "out", seconds, kind: "video" }; draw(); }

function draw() {
  clearInterval(ticking);
  if (!current) { fill(place()); return; }
  const c = current, first = c.name.split(" ")[0], time = h("span", { class: "time" });
  const who = h("button", { type: "button", class: "caller", onclick: () => openStudent(c.id) }, h("b", {}, c.name), c.programme && h("small", {}, c.programme));
  const end = (text) => h("button", { type: "button", class: "danger", onclick: (e) => act(e.currentTarget, () => post(`/api/calls/${c.event}/end`)) }, icon("end"), text);
  if (c.status === "ringing" && c.direction === "in" && !c.desk) {
    fill(place(), h("div", { class: "callbar ringing", role: "alertdialog", "aria-label": `${c.name} is calling` }, icon("call", 26), who, h("span", {}, "is calling"),
      h("button", { type: "button", class: "answer", onclick: async (e) => { const out = await act(e.currentTarget, () => post(`/api/calls/${c.event}/answer`)); if (out) { openStudent(out.id); show(c.event); } } }, icon("call"), "Answer"),
      h("button", { type: "button", onclick: () => { current = null; draw(); } }, "Not now")));
    return;
  }
  if (c.status === "ringing" || c.status === "answered") {
    const started = c.answered_at, live = c.status === "answered";
    const tick = () => fill(time, live ? timer(now() - started) : c.desk ? "Pick up your desk phone" : "Ringing");
    tick();
    if (live) ticking = setInterval(tick, 500);
    fill(place(), h("div", { class: `callbar${live ? " live" : ""}` }, icon("call", 24), who, time, end(live ? "End call" : "Cancel")));
    return;
  }
  // Wrap up: one tap for the outcome, then an optional note and follow-up.
  const missed = c.status !== "done", choices = missed ? ["Did not answer"] : me.outcomes.filter((o) => o !== "Did not answer");
  const pick = { outcome: missed ? "Did not answer" : null, next: null };
  const note = h("input", { type: "text", maxlength: 500, placeholder: missed ? "Add a note" : "What did they say?", "aria-label": "Note" }), save = h("button", { type: "button", class: "primary", disabled: !pick.outcome }, "Save");
  const chips = (items, key, group) => h("div", { class: "chips", role: "group", "aria-label": group }, items.map(([value, text]) => h("button", { type: "button", "aria-pressed": String(pick[key] === value), onclick: (e) => {
    pick[key] = pick[key] === value && key === "next" ? null : value;
    for (const b of e.currentTarget.parentNode.children) b.setAttribute("aria-pressed", String(b === e.currentTarget && pick[key] !== null));
    save.disabled = !pick.outcome;
  } }, text)));
  const send = async () => {
    const out = await act(save, () => post(`/api/calls/${c.event}/wrap`, { outcome: pick.outcome, note: note.value, next_at: pick.next, next_note: pick.next ? (note.value || `After the ${c.kind || "call"}: ${pick.outcome.toLowerCase()}`).slice(0, 140) : "" }), "Saved to the timeline.");
    if (out) { current = null; draw(); }
  };
  save.addEventListener("click", send);
  note.addEventListener("keydown", (e) => { if (e.key === "Enter" && pick.outcome) send(); });
  fill(place(), h("div", { class: "callbar wrap", role: "dialog", "aria-label": "Close the call" },
    h("header", {}, h("b", {}, missed ? `${first} did not answer` : `How did it go with ${first}?`), c.seconds ? h("span", {}, length(c.seconds)) : null, h("button", { type: "button", class: "quiet square", "aria-label": "Skip", onclick: () => { current = null; draw(); } }, icon("cross", 18))),
    chips(choices.map((o) => [o, o]), "outcome", "Outcome"), note, h("small", {}, "Next follow-up"), chips(nextTimes().map(([text, ms]) => [ms, text]), "next", "Next follow-up"), h("div", { class: "row end" }, save)));
}
