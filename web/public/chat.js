// Web chat. The visitor sees this chat only, never anything else we hold.
import { clock, fill, h, icon } from "/dom.js";
import { detailsForm } from "/form.js";
import { open } from "/open.js";

const KEY = "chat";
const saved = { get: () => { try { return JSON.parse(sessionStorage.getItem(KEY)); } catch { return null; } }, set: (v) => { try { v ? sessionStorage.setItem(KEY, JSON.stringify(v)) : sessionStorage.removeItem(KEY); } catch { /* private window */ } } };

export function chat(place, programmes, chosen) {
  let session = saved.get(), live = null, shown = false, count = 0;
  const body = h("div", { class: "chat-body" }), panel = h("section", { class: "chat-panel", "aria-label": "Chat with admissions", hidden: true }, h("header", {}, h("b", {}, "Chat with admissions"), h("button", { type: "button", "aria-label": "Close chat", onclick: () => toggle(false) }, icon("cross"))), body);
  const badge = h("i", { hidden: true }), opener = h("button", { type: "button", class: "chat-open", onclick: () => toggle(true) }, icon("webchat", 24), "Chat with us", badge);
  fill(place, panel, opener);

  function toggle(on) { shown = on; panel.hidden = !on; opener.hidden = on; badge.hidden = true; if (on) draw(); }
  async function draw() {
    if (!session) {
      fill(body, h("div", { class: "pad" }, h("p", {}, "Tell us who you are and a counsellor joins you here."), detailsForm({ programmes, chosen, button: "Start chat", onsend: async (details) => { session = await open("/open/chat", details); saved.set(session); listen(); draw(); } })));
      return;
    }
    const list = h("ol", { class: "said", "aria-live": "polite" }), words = h("input", { type: "text", placeholder: "Write a message", "aria-label": "Message", maxlength: 1000, autocomplete: "off" }), wrong = h("p", { class: "wrong" });
    const form = h("form", { class: "write", onsubmit: async (e) => { e.preventDefault(); const text = words.value.trim(); if (!text) return; words.value = ""; try { await open("/open/chat/say", { token: session.token, text }); refresh(); } catch (error) { words.value = text; fill(wrong, error.message); } } }, words, h("button", { class: "button", "aria-label": "Send" }, "Send"));
    fill(body, list, wrong, form);
    body.list = list;
    body.words = words;
    refresh();
    words.focus();
  }
  async function refresh() {
    let out;
    try { out = await open("/open/chat/history", { token: session.token }); } catch (error) { if (error.code === "LINK_ENDED") { session = null; saved.set(null); live?.close(); draw(); } return; }
    if (out.said.length > count && !shown) badge.hidden = false;
    count = out.said.length;
    if (!body.list?.isConnected) return;
    fill(body.list, h("li", { class: "note" }, session.wait_for_parent ? `Thank you, ${session.name}. We have sent your parent a link. A counsellor joins once they agree.` : `Hello ${session.name}. A counsellor is joining you.${session.given_to ? ` In this demo, that is ${session.given_to}.` : ""} What would you like to know?`),
      out.said.map((m) => m.kind === "checked" ? h("li", { class: "note" }, "Thank you, your number is confirmed.") : h("li", { class: m.mine ? "mine" : "" }, !m.mine && h("b", {}, m.by), h("span", {}, m.text), h("time", {}, clock(m.at)))),
      out.needs_code && h("li", { class: "note" }, "We sent a 4-digit code to the mobile number you gave. Type it here to confirm it is you."));
    body.list.scrollTop = body.list.scrollHeight;
  }
  function listen() { live?.close(); live = new EventSource(`/open/chat/${session.token}/live`); live.addEventListener("message", refresh); live.addEventListener("ready", refresh); live.onerror = () => {}; }
  if (session) listen();
  return { open: () => toggle(true) };
}
