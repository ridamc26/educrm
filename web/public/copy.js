// The student's own copy of what the institute holds.
import { $, bar, fill, h, when } from "/dom.js";
import { open, token } from "/open.js";

const CHANNEL = { call: "Phone call", whatsapp: "WhatsApp", sms: "SMS", email: "Email", webchat: "Web chat", video: "Video call", walkin: "Visit", website: "Website form" }, page = $("#page");
try {
  const d = await open(`/open/copy/${token()}`), agreed = { given: "Yes", asked: "Asked, not answered", refused: "No", withdrawn: "You asked us to stop", none: "Not asked" }[d.consent.state];
  fill(page, h("header", {}, h("b", {}, d.institute)), h("h1", {}, `What we hold about you, ${d.name.split(" ")[0]}`), h("dl", {}, [["Name", d.name], ["Contact", d.contacts.map((c) => h("span", { class: "block" }, bar(c)))], ["City", d.city || "Not given"], ["Programme", d.programme || "Not chosen"], ["Language", d.language], ["You reached us by", d.source], ["Since", when(d.since)], ["Permission to contact you", agreed]].map(([a, b]) => [h("dt", {}, a), h("dd", {}, b)])),
    h("h2", {}, "Our conversations"), h("ul", { class: "talks" }, d.talks.map((t) => h("li", {}, h("b", {}, CHANNEL[t.channel] || t.channel), h("span", {}, t.direction === "in" ? "from you" : "from us"), h("time", {}, when(t.at))))), h("p", {}, "To correct anything, or to have it deleted, reply to any message from us. We answer within 90 days."));
} catch (error) { fill(page, h("h1", {}, "This link has ended"), h("p", {}, error.message)); }
