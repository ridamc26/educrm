// The answer book: what drafts may say, what waits for a lead, and questions nobody has answered yet.
import { $, count, fill, h, short } from "/dom.js";
import { get, on, post } from "../api.js";
import { answerBox, removeAnswer } from "../answers.js";
import { act, empty, oops } from "../ui.js";

export function answersView(app) {
  const { me } = app, lead = me.role !== "counsellor", body = h("div", { class: "setup" });
  const find = h("input", { type: "search", placeholder: "Search the answers", "aria-label": "Search the answers", oninput: () => drawBook() });
  const root = h("div", { class: "screen" }, h("header", { class: "screen-head" }, h("div", {}, h("h1", {}, "Answers"), h("p", {}, "Drafts use the programme sheet first, then these. A question that neither covers is pointed out, never guessed.")),
    h("button", { type: "button", class: "primary", onclick: () => answerBox(me, {}, load) }, "Add an answer")), body);
  let data = null, book = null;

  const change = (a) => answerBox(me, { ...a, only: a.programme_id }, load);
  const ago = (at) => { const t = short(data.now - at); return t === "now" ? "just now" : `${t} ago`; };
  const who = (g) => g.students.length ? g.students.map((s) => h("button", { type: "button", class: "link", onclick: () => app.openStudent(s.id) }, s.name)) : count(g.asked_by, "student");

  function drawBook() {
    const q = find.value.trim().toLowerCase(), all = data.answers.filter((a) => a.state === "approved"), some = all.filter((a) => `${a.question} ${a.body} ${a.hindi} ${a.also.join(" ")}`.toLowerCase().includes(q));
    fill(book, h("div", { class: "table-wrap" }, h("table", { class: "book" }, h("thead", {}, h("tr", {}, ["Question", "Answer", "For", "Used", lead && ""].filter((t) => t !== false).map((t) => h("th", { class: t === "Used" ? "num" : "" }, t)))),
      h("tbody", {}, some.length ? some.map((a) => h("tr", {}, h("td", {}, h("b", {}, a.question), a.also.length > 0 && h("small", {}, `Also: ${a.also.join(" / ")}`)), h("td", {}, a.body, a.hindi && h("small", {}, a.hindi)), h("td", {}, a.programme || "Everyone"),
        h("td", { class: "num", title: `Written by ${a.by || "someone"}, approved by ${a.approved_by || "someone"}` }, a.used),
        lead && h("td", { class: "num" }, h("div", { class: "row end" }, h("button", { type: "button", class: "link", onclick: () => change(a) }, "Edit"), h("button", { type: "button", class: "link danger-text", onclick: () => removeAnswer(a, load) }, "Remove"))))) : h("tr", {}, h("td", { colspan: 5, class: "soft" }, all.length ? "No answer matches." : "Nothing here yet."))))));
  }

  function draw() {
    const waiting = data.answers.filter((a) => a.state === "waiting");
    fill(body,
      waiting.length > 0 && h("section", {}, h("h2", {}, lead ? "To approve" : "Waiting for your team lead", h("b", {}, waiting.length)), waiting.map((a) => h("div", { class: "alert new" }, h("div", { class: "grow" }, h("b", {}, a.question), h("p", {}, a.body), a.hindi && h("p", {}, a.hindi), h("small", {}, `${lead ? `Written by ${a.by}` : "Sent"}, ${ago(a.written_at)}${a.programme ? `, for ${a.programme} only` : ""}`)),
        lead && h("button", { type: "button", class: "link danger-text", onclick: () => removeAnswer(a, load) }, "Remove"), lead && h("button", { type: "button", onclick: () => change(a) }, "Edit"),
        lead && h("button", { type: "button", class: "primary", onclick: async (e) => { if (await act(e.currentTarget, () => post(`/api/answers/${a.id}`, {}), "Approved. Drafts use it from now on.")) load(); } }, "Approve")))),
      h("section", {}, h("h2", {}, "No answer yet", h("b", {}, data.open_total)), data.open.length ? h("ul", { class: "lines unanswered" }, data.open.map((g) => h("li", {}, h("div", { class: "grow" }, h("b", {}, `\u201c${g.text}\u201d`), h("small", {}, who(g), h("span", {}, g.programme || "No programme yet"), h("span", {}, ago(g.at)))),
        g.written ? h("small", {}, lead ? "Approve the answer above" : "An answer is waiting for approval") : h("button", { type: "button", onclick: () => answerBox(me, { question: g.text }, load) }, "Write an answer")))) : empty("Every question has an answer", "A question that drafts cannot answer appears here by itself.")),
      h("section", {}, h("div", { class: "row between" }, h("h2", {}, "In use", h("b", {}, data.answers.length - waiting.length)), h("div", { class: "search" }, find)), book = h("div", {})));
    drawBook();
  }
  async function load() { try { data = await get("/api/answers", { quiet: Boolean(data) }); draw(); } catch (error) { oops(error); } }
  load();
  const offs = [on("answers", load), on("student", () => { clearTimeout(load.soon); load.soon = setTimeout(load, 1200); })];
  return { root, change: () => {}, leave: () => { offs.forEach((off) => off()); clearTimeout(load.soon); } };
}
