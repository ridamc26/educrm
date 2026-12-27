// The one timeline. Every channel hangs on the same margin line.
import { clock, count, dayName, fill, h, icon, length, withBars } from "/dom.js";

export const CHANNEL = { call: "Call", whatsapp: "WhatsApp", sms: "SMS", email: "Email", webchat: "Web chat", video: "Video", walkin: "Front desk", website: "Website", crm: "Office" };
const TICKS = { sending: "Sending", sent: "Sent", delivered: "Delivered", read: "Read", failed: "Not sent" };
const VIA = { website: "the website", webchat: "web chat", whatsapp: "WhatsApp", sms: "SMS", email: "email", walkin: "the front desk", fair: "an education fair", import: "an imported list", call: "a phone call", "private link": "a private link" };

function headline(e, first, stages) {
  const by = e.by || "The office", m = e.meta;
  switch (e.kind) {
    case "enquiry": return m.about ? `${first} asked about ${m.about}` : `${first} started an enquiry`;
    case "call":
      if (e.status === "ringing") return e.direction === "in" ? `${first} is calling` : `${by} is calling ${first}`;
      if (e.status === "answered") return `${by} and ${first} are talking`;
      if (e.status === "missed") return e.direction === "in" ? `${first} called and nobody answered` : `${by} called, no answer`;
      if (e.status === "failed") return "The call did not go through";
      return e.direction === "in" ? `${first} called, ${length(m.seconds || 0)}` : `${by} called, ${length(m.seconds || 0)}`;
    case "video":
      if (e.status === "waiting") return `Video link sent. Waiting for ${first} to join`;
      if (e.status === "answered") return "On a video call now";
      return e.status === "missed" ? `${first} did not join the video call` : `Video call with ${by}, ${length(m.seconds || 0)}`;
    case "visit": return `${first} came to the front desk`;
    case "note": return `Note by ${by}`;
    case "stage": return m.to === "closed" ? `Closed: ${m.why || "not joining"}` : `Moved to ${stages[m.to] || m.to}`;
    case "assigned": return m.from ? `Moved from ${m.from} to ${m.to}` : `Given to ${m.to || "nobody yet"}`;
    case "checked": return `${first} confirmed this chat with the code we sent`;
    case "consent": {
      const who = m.by === "parent" ? "A parent" : first;
      return { given: `${who} agreed to be contacted, through ${VIA[m.via] || m.via}`, asked: `Permission asked by ${VIA[m.via] || m.via}`, refused: `${who} said no to being contacted`, withdrawn: `${who} asked us to stop` }[m.state];
    }
    default: return e.direction === "in" ? first : e.meta.to === "parent" ? `${by} to a parent` : by;
  }
}

function under(e) {
  const m = e.meta, bits = [];
  if (e.kind === "message" && e.direction === "out") bits.push(h("span", { class: e.status === "failed" ? "red" : "" }, e.status === "failed" ? `Not sent. ${m.error || ""}` : TICKS[e.status] || ""));
  if (m.template) bits.push(h("span", {}, `Template: ${m.template}`));
  if (m.outcome) bits.push(h("b", {}, m.outcome));
  if (m.waited) bits.push(h("span", {}, `Waited ${length(m.waited)}`));
  if (m.number) bits.push(h("span", {}, `Token ${m.number}`));
  if (m.saved) bits.push(h("span", {}, `${count(m.saved, "contact")} hidden and saved`));
  if (m.auto) bits.push(h("span", {}, m.auto));
  if (e.kind === "assigned" && m.why) bits.push(h("span", {}, m.why));
  if (m.unproven) bits.push(h("span", { class: "red" }, "Typed this number in web chat. Not confirmed"));
  return bits.length ? h("p", { class: "under" }, bits) : null;
}

const FILES = { image: "A picture", audio: "A voice message", video: "A video", sticker: "A sticker", location: "A place on the map", contacts: "A contact card" };
const file = (m) => h("p", { class: "file" }, icon("alert", 16), `${FILES[m.attachment] || "A file"} arrived that EduCRM cannot open yet`, m.files?.length ? [": ", withBars(m.files.join(", "))] : null);

export function drawTimeline(list, data, me, { reply, earlier, only } = {}) {
  const first = data.student.name.split(" ")[0], rows = [];
  if (data.more) rows.push(h("li", { class: "earlier" }, h("button", { type: "button", class: "link", onclick: earlier }, "Show earlier")));
  let last = "";
  for (const e of only ? data.events.filter((x) => x.channel === only) : data.events) {
    const name = dayName(e.at);
    if (name !== last) { rows.push(h("li", { class: "date" }, h("span", {}, name))); last = name; }
    const quiet = ["stage", "assigned", "consent", "checked"].includes(e.kind), side = e.kind === "note" ? "note" : e.direction;
    rows.push(h("li", { class: `entry ${side}${quiet ? " quiet-entry" : ""}${e.status === "missed" && e.direction === "in" ? " missed" : ""}`, data: { id: e.id } },
      h("div", { class: "margin" }, h("time", { datetime: new Date(e.at).toISOString() }, clock(e.at)), !quiet && h("span", {}, e.kind === "note" ? "Note" : CHANNEL[e.channel])),
      h("i", { class: "knot" }, icon(e.kind === "note" ? "note" : e.channel, 16)),
      h("div", { class: "said" }, h("h4", {}, headline(e, first, me.stages)), e.meta.subject && h("p", { class: "subject" }, withBars(e.meta.subject)),
        e.text && h("p", { class: "words" }, withBars(e.text)), e.meta.attachment && file(e.meta), under(e)),
      e.kind === "message" && e.direction === "in" && reply && h("button", { type: "button", class: "link reply", onclick: () => reply(e) }, "Reply")));
  }
  fill(list, rows);
}
