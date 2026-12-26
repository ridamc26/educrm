// Writing one answer for every student: used beside the reply box and on the Answers screen.
import { $, fill, h, icon } from "/dom.js";
import { post } from "./api.js";
import { act, confirmBox, dialog, field, select } from "./ui.js";

// `about` may hold an answer to change, or a question that has none yet.
export function answerBox(me, about = {}, done = () => {}) {
  const old = Boolean(about.id), waits = me.role === "counsellor";
  const question = h("input", { type: "text", required: true, maxlength: 200, value: about.question || "" }), body = h("textarea", { rows: 3, required: true, maxlength: 600, placeholder: "Yes, every room has wifi." }), hindi = h("textarea", { rows: 2, maxlength: 600 });
  const also = h("textarea", { rows: 2, placeholder: "One on each line" }), programme = select([["", "Every programme"], ...me.programmes.map((p) => [p.id, `${p.name} only`])], about.only || "");
  body.value = about.body || "";
  hindi.value = about.hindi || "";
  also.value = (about.also || []).join("\n");
  const more = h("details", { open: Boolean(about.hindi || about.also?.length) }, h("summary", { class: "link" }, "Add it in Hindi, or other ways of asking"), h("div", { class: "stack" }, field("Answer in Hindi", hindi, "Used when the student writes in Hindi."), field("Also asked as", also)));
  const box = dialog(old ? "Change this answer" : "Answer this for every student", h("form", { class: "stack", onsubmit: async (e) => {
    e.preventDefault();
    const values = { question: question.value, body: body.value, hindi: hindi.value, also: also.value.split("\n"), programme_id: programme.value ? Number(programme.value) : null };
    const out = await act($("button.primary", box), () => post(old ? `/api/answers/${about.id}` : "/api/answers", values), waits ? "Saved. Your team lead checks it before other drafts use it." : "Saved. Drafts use it from now on.");
    if (out) { box.close(); done(values.body.trim(), out); }
  } }, field("Question", question, "Leave out the student's name and anything private."), field("Answer", body), field("For", programme), more,
    h("div", { class: "row end" }, h("button", { class: "primary" }, about.id && about.state === "waiting" ? "Save and approve" : about.reply ? "Save and add to reply" : "Save"))), { wide: true });
  (question.value ? body : question).focus();
}

export async function removeAnswer(answer, done) {
  if (await confirmBox("Remove this answer?", `Drafts stop using it at once. \u201c${answer.question}\u201d will be pointed out as an open question again.`, "Remove", { danger: true }))
    if (await act(null, () => post(`/api/answers/${answer.id}`, { remove: true }), "Removed.")) done();
}

// Has the reply in the box dealt with this question? Quoting it back does not count.
export function dealtWith(reply, question) {
  const said = reply.replaceAll(question.text, " ").replaceAll(question.text.replace(/\?$/, ""), " ").toLowerCase();
  return question.words.some((word) => { const stem = word.length > 5 ? word.slice(0, -2) : word; return new RegExp(`(^|[^\\p{L}\\p{N}])${stem.replace(/[^\p{L}\p{M}\p{N}]/gu, "")}`, "u").test(said); });
}

// The strip above the reply box: what no draft can answer yet.
export function drawGaps(strip, questions, reply, { write, check, settle, near }) {
  strip.hidden = !questions.length;
  if (strip.hidden) return;
  const open = questions.filter((q) => !dealtWith(reply, q));
  fill(strip, h("p", {}, icon(open.length ? "alert" : "check", 18), open.length ? open.length === 1 ? "One question has no ready answer" : `${open.length} questions have no ready answer` : "Your reply covers everything they asked"),
    h("ul", {}, questions.map((q) => {
      const covered = !open.includes(q);
      return h("li", { class: covered ? "covered" : "" }, covered && icon("check", 16), h("span", {}, `\u201c${q.text}\u201d`), covered ? h("small", {}, "In your reply") : h("div", { class: "row" },
        h("button", { type: "button", class: "link", onclick: () => write(q) }, "Write an answer"), h("button", { type: "button", class: "link", onclick: () => check(q) }, "Say you will check"),
        h("button", { type: "button", class: "quiet square small", "aria-label": "More for this question", onclick: (e) => near(q, e.currentTarget, settle) }, icon("more", 18))));
    })));
}
