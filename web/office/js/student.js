// One student: who they are, what to do next, everything said so far, and the reply box.
import { $, bar, day, fill, h, icon, now, rupees, stepText, when, whenIn, withBars } from "/dom.js";
import { get, post } from "./api.js";
import { CHANNEL, drawTimeline } from "./timeline.js";
import { act, confirmBox, dialog, dayAt, field, menu, nextTimes, oops, select, toast } from "./ui.js";
import { answerBox, drawGaps } from "./answers.js";
import { startCall } from "./calls.js";
import { startVideo } from "./video.js";

const LABEL = { own: "", second: "Second", parent: "Parent's", typed: "Typed in a form, not confirmed" };
const local = (ms) => { const d = new Date(ms - new Date().getTimezoneOffset() * 6e4); return d.toISOString().slice(0, 16); };

const promise = (q) => `You also asked: \u201c${q.text}\u201d I will check and tell you ${new Date(now()).getHours() < 16 ? "today" : "tomorrow"}.`;

export class StudentPage {
  constructor(me, { nextUp } = {}) {
    this.me = me;
    this.id = null;
    this.drafts = new Map(); // unsent words stay with their student
    this.nextUp = nextUp; // who comes after this student in the queue
    this.main = h("section", { class: "page", "aria-label": "Student", onclick: (e) => { if (!e.target.closest(".brief")) this.drawer(); } });
    this.side = h("aside", { class: "facts", "aria-label": "Details", onkeydown: (e) => { if (e.key === "Escape") this.drawer(); } });
  }

  // In a narrow window the details and the list step aside. A button opens each one over the page.
  drawer(name = "") {
    const frame = this.main.parentElement;
    for (const one of ["facts", "list"]) frame?.classList.toggle(`show-${one}`, one === name && !frame.classList.contains(`show-${one}`));
    if (name) $(name === "facts" ? ".facts button" : ".queue button", frame)?.focus();
  }

  async open(id, why) {
    if (this.id && this.words) this.drafts.set(this.id, this.words.value);
    this.id = id;
    this.drawer();
    this.limit = 60;
    this.built = false;
    try {
      this.data = await post(`/api/students/${id}/open`, { events: this.limit, ...(why && { why }) });
    } catch (error) {
      if (error.code === "REASON_NEEDED") return this.askWhy(id);
      this.id = null;
      oops(error);
      return false;
    }
    this.build();
    return true;
  }

  askWhy(id) {
    const reasons = ["Complaint", "Quality check", "Escalation", "Data request"];
    fill(this.side);
    fill(this.main, h("div", { class: "ask-why" }, h("h2", {}, "Why do you need this record?"), h("p", {}, "Managers work with totals. Opening one student's record needs a reason, and the reason is written in the log."),
      h("div", { class: "row wrap" }, reasons.map((r) => h("button", { type: "button", onclick: () => this.open(id, r) }, r)))));
    return true;
  }

  async refresh() {
    const id = this.id;
    if (!id || !this.built) return;
    try {
      const data = await post(`/api/students/${id}/open`, { events: this.limit, live: true }, { quiet: true });
      if (id !== this.id) return;
      this.data = data;
      this.draw();
    } catch (error) {
      if (error.code === "NOT_YOURS" && id === this.id) this.clear("This student has moved to another counsellor.");
    }
  }

  clear(text = "") {
    this.id = null;
    this.built = false;
    fill(this.side);
    fill(this.main, h("div", { class: "empty" }, h("h3", {}, text || "Choose a student"), h("p", {}, text ? "Pick the next one from your list." : "Their whole story opens here, from every channel.")));
  }

  build() {
    this.head = h("header", { class: "student-head" });
    this.step = h("div", { class: "next" });
    this.ways = h("div", { class: "ways", role: "group", "aria-label": "Show one channel" });
    this.list = h("ol", { class: "timeline" });
    this.scroll = h("div", { class: "scroll", tabindex: "0", "aria-label": "Timeline", onscroll: () => this.scrolled() }, this.list);
    new ResizeObserver(() => this.toEnd()).observe(this.scroll);
    this.box = h("div", { class: "composer" });
    fill(this.main, this.head, this.step, this.ways, this.scroll, this.box);
    this.channel = this.only = null;
    this.template = null;
    this.words = null;
    this.atEnd = this.built = true;
    this.draw(true);
  }

  get may() { return this.me.role !== "manager" && !this.data.student.erased_at; }

  // The newest message stays in view until the reader scrolls away. A window or reply box that changes size also moves the page, and does not count.
  scrolled() {
    const { clientHeight, scrollHeight, scrollTop } = this.scroll, size = `${clientHeight} ${scrollHeight}`;
    if (size === this.size) this.atEnd = scrollHeight - scrollTop - clientHeight < 90;
    this.size = size;
    this.dates();
  }
  toEnd() { if (this.atEnd) this.scroll.scrollTop = this.scroll.scrollHeight; this.dates(); }

  draw(first = false) {
    this.drawHead();
    this.drawStep();
    this.drawWays();
    drawTimeline(this.list, this.data, this.me, { only: this.only, reply: this.may ? (e) => { this.pick(this.data.channels.find((c) => c.id === e.channel && c.ready) ? e.channel : this.channel); this.words?.focus(); } : null,
      earlier: async () => { const from = this.scroll.scrollHeight; this.limit += 100; await this.refresh(); this.scroll.scrollTop = this.scroll.scrollHeight - from; } });
    requestAnimationFrame(() => this.toEnd());
    this.drawFacts();
    if (this.may) this.drawBox(first); else fill(this.box);
    this.box.hidden = !this.may;
  }

  drawWays() {
    const all = Object.entries(this.data.ways), button = (key, words, n) => h("button", { type: "button", "aria-pressed": String(this.only === key), onclick: () => { this.only = key; this.atEnd = true; this.draw(); } }, key && icon(key, 15), words, h("b", {}, n));
    fill(this.ways, all.length > 1 && [button(null, "All", all.reduce((sum, [, n]) => sum + n, 0)), all.map(([key, n]) => button(key, CHANNEL[key], n))]);
  }

  // ---- top of the page -----------------------------------------------------------
  drawHead() {
    const s = this.data.student, stages = Object.entries(this.me.stages).filter(([k]) => k !== "closed"), here = stages.findIndex(([k]) => k === s.stage);
    fill(this.head,
      h("div", { class: "who" }, h("h1", {}, s.name), h("p", {}, s.programme ? h("b", {}, s.programme) : h("b", {}, "No programme yet"), s.city && h("span", {}, s.city), h("span", {}, s.language), s.adult === 0 && h("span", { class: "tag red" }, "Under 18"), s.stage === "closed" && h("span", { class: "tag" }, "Closed"))),
      this.may && h("div", { class: "row" },
        h("button", { type: "button", class: "primary", title: "Call (C)", disabled: !this.data.rule.open, onclick: (e) => this.call(e.currentTarget) }, icon("call"), "Call"),
        h("button", { type: "button", title: "Video call", disabled: !this.data.rule.open, onclick: (e) => this.video(e.currentTarget) }, icon("video"), "Video"),
        h("button", { type: "button", class: "square", "aria-label": "More actions", onclick: (e) => this.more(e.currentTarget) }, icon("more"))),
      this.me.role === "manager" && h("div", { class: "row" }, h("button", { type: "button", class: "square", "aria-label": "More actions", onclick: (e) => this.more(e.currentTarget) }, icon("more"))),
      h("div", { class: "brief" }, this.nextUp && h("button", { type: "button", class: "link to-list", onclick: () => this.drawer("list") }, "My list"), this.contacts(), h("button", { type: "button", class: "link", onclick: () => this.drawer("facts") }, "Details")),
      h("ol", { class: "stages", "aria-label": "Stage" }, stages.map(([key, name], i) => h("li", { class: i < here ? "done" : i === here ? "here" : "" },
        h("button", { type: "button", disabled: !this.may || i === here, "aria-current": i === here ? "step" : null, title: this.may ? `Move to ${name}` : name, onclick: () => this.move(key) }, name)))));
  }

  drawStep() {
    const n = this.data.next, buttons = { call: ["Call now", "call", (b) => this.call(b)], reply: ["Write a reply", "note", (b) => this.answer(n.channel, b)], meet: ["I am with them now", "check", (b) => act(b, () => post(`/api/students/${this.id}/meet`), "Marked as met.")],
      ask: ["Ask the parent", "sms", (b) => this.askConsent(b)], answer: ["Answer it", "note", (b) => this.answer(this.channel === "note" ? null : this.channel, b)], plan: ["Plan a follow-up", "clock", () => this.plan()] }[n.do];
    this.step.classList.toggle("calm", n.do === "none");
    const after = n.do === "none" && this.nextUp?.(), held = $(":focus-visible", this.step);
    fill(this.step, h("p", {}, h("span", { class: "mark" }, stepText(n))), this.may && buttons && h("button", { type: "button", onclick: (e) => buttons[2](e.currentTarget) }, icon(buttons[1], 18), buttons[0]),
      after && h("button", { type: "button", title: "Next student (N)", onclick: after.open }, `Next: ${after.name}`));
    if (held) $("button", this.step)?.focus();
  }

  contacts() { return h("ul", { class: "contacts" }, this.data.contacts.map((c) => h("li", {}, icon(c.kind === "email" ? "email" : c.kind === "whatsapp" ? "whatsapp" : "phone", 18), bar(c), LABEL[c.label] && h("small", {}, LABEL[c.label])))); }

  // ---- details -----------------------------------------------------------------------
  drawFacts() {
    const { student: s, consent, rule } = this.data, may = this.may;
    const row = (name, ...value) => [h("dt", {}, name), h("dd", {}, value)];
    const agreed = { given: `Yes, ${consent.given_by === "parent" ? "by a parent, " : ""}${consent.at ? day(consent.at) : ""}`, asked: "Asked, no answer yet", refused: "Said no", withdrawn: "Asked us to stop", none: "Not asked yet" }[consent.state];
    fill(this.side, h("button", { type: "button", class: "quiet square shut", "aria-label": "Close details", onclick: () => this.drawer() }, icon("cross")),
      h("section", {}, h("h3", {}, "Contact"), this.contacts(),
        h("p", { class: "small" }, "Hidden from everyone. EduCRM dials and sends for you."), may && h("button", { type: "button", class: "link", onclick: () => this.addContact() }, "Add or replace a contact")),
      h("section", {}, h("h3", {}, "Next follow-up"), s.next_at ? h("p", { class: s.next_at < now() ? "red" : "" }, h("b", {}, when(s.next_at)), s.next_note && h("span", { class: "block" }, withBars(s.next_note))) : h("p", { class: "soft" }, "Nothing planned"),
        may && h("button", { type: "button", class: "link", onclick: () => this.plan() }, s.next_at ? "Change" : "Plan one")),
      h("section", {}, h("h3", {}, "In short"), h("p", {}, this.data.summary)),
      h("section", {}, h("h3", {}, "Details"), h("dl", {},
        row("Counsellor", s.owner || "Nobody yet"), s.assigned_why && row("Why", s.assigned_why), row("Came through", this.me.sources[s.source] || s.source), row("Since", day(s.created_at)),
        s.adult === 0 && row("Parent", s.guardian || "Not named"), row("Permission", h("span", { class: rule.open ? "" : "red" }, agreed)), s.closed_why && row("Closed", s.closed_why)),
        may && h("button", { type: "button", class: "link", onclick: () => this.edit() }, "Edit details")));
  }

  // ---- the reply box -------------------------------------------------------------------
  pick(id) { this.channel = id; this.template = null; this.drawBox(); }

  drawBox(first = false) {
    const { channels, rule, events } = this.data;
    const last = [...events].reverse().find((e) => e.direction === "in" && ["whatsapp", "email", "webchat", "sms"].includes(e.channel));
    const ready = channels.filter((c) => c.ready);
    if (first || !this.channel || (this.channel !== "note" && !ready.some((c) => c.id === this.channel))) this.channel = ready.find((c) => c.id === last?.channel)?.id || ready[0]?.id || "note";
    if (!this.words) {
      this.words = h("textarea", { rows: 3, "aria-label": "Message", maxlength: 2000, onkeydown: (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $(".send", this.box)?.click(); } }, oninput: () => { this.template = null; this.problem.hidden = true; this.grow(); this.price(); this.drawGaps(); } });
      this.words.value = this.drafts.get(this.id) || "";
      this.subject = h("input", { type: "text", placeholder: "Subject", "aria-label": "Subject", maxlength: 150 });
      const mail = [...events].reverse().find((e) => e.channel === "email" && e.meta.subject);
      if (mail) this.subject.value = /^re:/i.test(mail.meta.subject) ? mail.meta.subject : `Re: ${mail.meta.subject}`;
    }
    const c = channels.find((x) => x.id === this.channel), note = this.channel === "note", blocked = !note && !rule.open, needs = c && !c.free_text;
    this.words.placeholder = blocked ? "Locked until permission is given" : note ? "Write a note for the office. The student never sees it." : needs ? "Pick a template to send" : `Reply to ${this.data.student.name.split(" ")[0]} on ${CHANNEL[this.channel]}`;
    this.words.readOnly = Boolean(needs) || blocked;
    this.words.classList.toggle("needs", Boolean(needs));
    if (needs && !this.template) this.words.value = "";
    const hint = blocked ? rule.why : note ? "Phone numbers in notes are hidden automatically." : this.channel === "whatsapp" ? (c.free_text ? `Free text until ${whenIn(c.until)}` : "They have not written on WhatsApp in the last 24 hours, so it needs a template") : this.channel === "sms" ? "SMS in India needs an approved template" : "";
    this.cost = h("span", { class: "cost" });
    this.gaps = h("section", { class: "gaps", "aria-label": "Questions with no ready answer", "aria-live": "polite" });
    fill(this.box,
      h("div", { class: "tabs", role: "tablist", "aria-label": "Reply by" }, ready.map((x) => h("button", { type: "button", role: "tab", "aria-selected": String(x.id === this.channel), onclick: () => this.pick(x.id) }, icon(x.id, 17), CHANNEL[x.id])),
        h("button", { type: "button", role: "tab", "aria-selected": String(note), onclick: () => this.pick("note") }, icon("note", 17), "Note")),
      this.data.chat_unproven && this.channel === "webchat" && h("p", { class: "warn" }, icon("alert", 18), h("span", {}, "Someone typed this student's number into web chat. Confirm it is them before sharing details."), h("button", { type: "button", onclick: (e) => act(e.currentTarget, () => post(`/api/students/${this.id}/check-chat`), "Code sent to the number on file.") }, "Send a code")),
      this.gaps, this.channel === "email" && this.subject, this.problem = h("p", { class: "warn", role: "alert", hidden: true }), this.words,
      h("div", { class: "row under-box" }, !note && !blocked && c?.free_text && h("button", { type: "button", class: "quiet", onclick: (e) => this.draftFor(e.currentTarget) }, icon("spark", 18), "Draft a reply"),
        !note && !blocked && h("button", { type: "button", class: "quiet", onclick: (e) => this.templates(e.currentTarget) }, icon("day", 18), "Templates"), h("small", { class: blocked ? "red" : "" }, hint), this.cost,
        h("button", { type: "button", class: "primary send", title: "Ctrl + Enter", disabled: blocked, onclick: (e) => this.send(e.currentTarget) }, note ? "Save note" : "Send")));
    this.price();
    this.grow();
    this.drawGaps();
  }

  // ---- questions that neither the programme sheet nor the answer book covers ------------------
  drawGaps() {
    const c = this.data.channels.find((x) => x.id === this.channel), typing = c?.free_text && this.data.rule.open; // a template cannot answer them
    drawGaps(this.gaps, typing ? this.data.questions : [], this.words.value, {
      write: (q) => answerBox(this.me, { question: q.text, reply: true }, (body) => { this.words.value = this.words.value.replace(promise(q), ""); this.addLine(body); }),
      check: async (q) => { if (!this.words.value.trim()) await this.draftFor(null); if (!this.words.value.includes(q.text)) this.addLine(promise(q)); },
      settle: (q) => act(null, () => post(`/api/students/${this.id}/questions/${q.id}`), "Taken off the list.").then(() => this.refresh()),
      near: (q, button, settle) => menu(button, [q.line && { icon: "day", text: `Add what the programme sheet says about ${q.near}`, act: () => this.addLine(q.line) }, { icon: "check", text: "Already answered, take it off", act: () => settle(q) }]),
    });
  }
  addLine(text) { // before the draft's closing question and their name
    const said = this.words.value.trimEnd(), end = [this.closing && ` ${this.closing}\n`, `\n${this.me.name.split(" ")[0]}`].map((x) => x ? said.lastIndexOf(x) : -1).find((at) => at >= 0) ?? said.length;
    this.words.value = `${said.slice(0, end)} ${text}${said.slice(end)}`.trim();
    this.template = null;
    this.grow();
    this.price();
    this.drawGaps();
    this.words.focus();
  }

  price() {
    const c = this.data.channels.find((x) => x.id === this.channel);
    if (this.cost) fill(this.cost, !c || this.channel === "note" || !this.data.rule.open ? "" : c.cost ? `Costs ${c.cost >= 100 ? rupees(c.cost / 100, 2) : `${c.cost} paise`}` : "Free");
  }
  dates() { // the date held at the top steps aside as soon as the next one reaches it
    const all = [...this.list.querySelectorAll(".date")], edges = all.map((d) => d.getBoundingClientRect());
    all.forEach((d, i) => { d.style.visibility = edges[i + 1] && edges[i + 1].top < edges[i].bottom - 2 ? "hidden" : ""; });
  }
  grow() { const w = this.words; if (w) { w.style.height = "auto"; w.style.height = `${Math.min(w.scrollHeight + 2, 190)}px`; } }

  async send(button) {
    const text = this.words.value.trim(), id = this.id;
    if (!text) { this.words.focus(); return; }
    this.problem.hidden = true;
    const done = await act(button, () => this.channel === "note" ? post(`/api/students/${id}/note`, { text }) : post(`/api/students/${id}/send`, { channel: this.channel, text, subject: this.channel === "email" ? this.subject.value : "", template: this.template?.id }).catch((error) => {
      if (error.code !== "CONTACT_BLOCKED") throw error;
      fill(this.problem, icon("alert", 18), h("span", {}, error.message)); // beside the words it is about
      this.problem.hidden = false;
      this.words.focus();
    }));
    if (!done) return;
    if (this.channel === "note") toast(done.hidden ? "Note saved. A phone number or address in it was hidden." : "Note saved.");
    this.words.value = "";
    this.template = null;
    this.drafts.delete(id);
    this.atEnd = true;
    await this.refresh();
  }

  answer(channel, button) { // open the right channel, and write a first draft unless they have begun
    this.pick(channel);
    this.words?.focus();
    if (this.words && !this.words.value.trim() && this.data.channels.find((c) => c.id === this.channel)?.free_text) this.draftFor(button);
  }
  async draftFor(button) {
    const out = await act(button, () => post(`/api/students/${this.id}/draft`));
    if (!out) return;
    this.words.value = out.text;
    this.closing = out.close;
    this.data.questions = out.missed;
    this.grow();
    this.drawGaps();
    this.words.focus();
    const from = out.from.endsWith("on this server") ? `by ${out.from}` : `from the ${out.from}`, left = out.missed.length;
    toast(left ? `Draft written ${from}. ${left === 1 ? "One question is" : `${left} questions are`} still open.` : `Draft written ${from}. Check it, then send.`);
  }

  async templates(button) {
    const out = await act(button, () => get(`/api/students/${this.id}/templates`));
    if (!out) return;
    if (!out.templates.length) { toast("Choose the programme first, so templates can be filled in.", { bad: true }); return; }
    const box = dialog("Templates", h("ul", { class: "template-list" }, out.templates.map((t) => h("li", {}, h("button", { type: "button", onclick: () => { this.template = t; this.words.value = t.text; box.close(); this.grow(); this.words.focus(); } }, h("b", {}, t.title), h("small", {}, t.language), h("span", {}, t.text))))), { wide: true });
  }

  // ---- actions ---------------------------------------------------------------------------
  call(button) { return startCall(this.id, button); }
  video(button) {
    const ways = this.data.channels.filter((c) => c.ready && c.id !== "webchat");
    menu(button, ways.map((c) => ({ icon: c.id, text: `Send the link by ${CHANNEL[c.id]}`, act: () => startVideo(this.id, c.id, this.data.student.name, this.me.name) })));
  }

  async move(stage) {
    if (stage === "closed") return this.closeStudent();
    const before = this.data.student.stage, name = this.me.stages[stage];
    const out = await act(null, () => post(`/api/students/${this.id}/move`, { stage }));
    if (out) { const id = this.id; toast(`Moved to ${name}.`, { undo: before === "closed" ? null : () => act(null, () => post(`/api/students/${id}/move`, { stage: before })) }); this.refresh(); }
  }
  closeStudent() {
    const reasons = ["Joined another college", "Fee is too high", "Chose a different city", "Dropped the plan this year", "Not eligible"];
    const box = dialog("Why is this student not joining?", h("div", { class: "stack" }, reasons.map((why) => h("button", { type: "button", onclick: async (e) => { if (await act(e.currentTarget, () => post(`/api/students/${this.id}/move`, { stage: "closed", why }), "Closed.")) { box.close(); this.refresh(); } } }, why))));
  }

  plan() {
    const s = this.data.student, id = this.id, time = h("input", { type: "datetime-local", value: s.next_at ? local(s.next_at) : local(dayAt(1, 11)) }), note = h("input", { type: "text", maxlength: 140, value: s.next_note || "", placeholder: "For example: ask about the loan" });
    const save = async (ms) => { if (await act(null, () => post(`/api/students/${id}/plan`, { at: ms, note: note.value }), ms ? `Follow-up planned for ${whenIn(ms)}.` : "Follow-up removed.")) { box.close(); this.refresh(); } };
    const box = dialog("Plan the next follow-up", h("div", { class: "stack" }, field("What for?", note), h("div", { class: "row wrap" }, nextTimes().map(([name, ms]) => h("button", { type: "button", onclick: () => save(ms) }, name))),
      field("Or choose a time", time), h("div", { class: "row end" }, s.next_at && h("button", { type: "button", class: "quiet", onclick: () => save(null) }, "Remove"), h("button", { type: "button", class: "primary", onclick: () => save(new Date(time.value).getTime()) }, "Save"))));
  }

  addContact() {
    const id = this.id, value = h("input", { type: "text", inputmode: "tel", autocomplete: "off", placeholder: "Mobile number or email" }), label = select([["own", "Student's own"], ["second", "Second contact"], ["parent", "Parent's"]], "own");
    const box = dialog("Add or replace a contact", h("form", { class: "stack", onsubmit: async (e) => { e.preventDefault(); if (await act($("button.primary", box), () => post(`/api/students/${id}/edit`, { contact: value.value, label: label.value }), "Saved and hidden.")) { box.close(); this.refresh(); } } },
      h("p", {}, "Type the number the student gives you. Once saved, nobody can read it back."), field("Number or email", value), field("Whose is it?", label), h("div", { class: "row end" }, h("button", { class: "primary" }, "Save"))));
    value.focus();
  }

  edit() {
    const s = this.data.student, id = this.id, name = h("input", { type: "text", value: s.name, maxlength: 60 }), programme = select([["", "Choose"], ...this.me.programmes.map((p) => [p.id, p.name])], s.programme_id), language = select(this.me.languages.map((l) => [l, l]), s.language), age = select([["", "Not known"], ["yes", "18 or older"], ["no", "Under 18"]], s.adult === null ? "" : s.adult ? "yes" : "no");
    const box = dialog("Edit details", h("form", { class: "stack", onsubmit: async (e) => { e.preventDefault(); const body = { name: name.value, language: language.value, ...(programme.value && { programme_id: Number(programme.value) }), ...(age.value && { adult: age.value === "yes" }) }; if (await act($("button.primary", box), () => post(`/api/students/${id}/edit`, body), "Saved.")) { box.close(); this.refresh(); } } },
      field("Name", name), field("Programme", programme), field("Language", language), field("Age", age, "Under 18, a parent must agree before the office can call or message."), h("div", { class: "row end" }, h("button", { class: "primary" }, "Save"))));
  }

  async askConsent(button) { if (await act(button, () => post(`/api/students/${this.id}/consent`), "Permission request sent.")) this.refresh(); }

  more(button) {
    const s = this.data.student, manager = this.me.role === "manager";
    menu(button, [
      !manager && { icon: "clock", text: "Plan a follow-up", act: () => this.plan() }, !manager && { icon: "check", text: "Ask for permission to contact", act: () => this.askConsent() },
      !s.erased_at && this.me.role !== "counsellor" && { icon: "out", text: "Send the student a copy of their data", act: async () => { if (await confirmBox("Send a copy of their data?", `${s.name.split(" ")[0]} gets a private link on their own email or phone. It works for 48 hours. Nothing is shown or downloaded here.`, "Send the link")) act(null, () => post(`/api/students/${this.id}/copy`), "Sent to the student."); } },
      this.me.demo && { icon: "phone", text: "Hold this student's phone (demo)", act: () => holdPhone(this.me, s.name) },
      !manager && s.stage !== "closed" && { icon: "cross", text: "Close: not joining", act: () => this.closeStudent() },
      manager && !s.erased_at && { icon: "cross", danger: true, text: "Erase this student's details", act: async () => { if (await confirmBox("Erase this student?", "Name, contacts and every message are removed for good. The log keeps only that a record existed. This cannot be undone. From 13 May 2027 the DPDP Rules ask you to keep some records for a year, so check with your legal adviser first.", "Erase", { danger: true })) { await act(null, () => post(`/api/students/${this.id}/erase`, { sure: true }), "Erased."); this.refresh(); } } },
    ]);
  }
}

export function holdPhone(me, name = "") { // at the right edge of the screen, beside this window
  const { availLeft = 0, availTop = 0, availWidth, availHeight } = screen;
  window.open(`${me.public_url}/phone${name ? `#${encodeURIComponent(name)}` : ""}`, "phone", `popup,width=390,height=${Math.min(844, availHeight - 40)},left=${availLeft + availWidth - 406},top=${availTop}`);
}
