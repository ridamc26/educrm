// The counselling pipeline: drag a student, or use the keyboard, to move a stage.
import { fill, h, now, short, when, whenIn } from "/dom.js";
import { on, post } from "../api.js";
import { act, oops, select, toast } from "../ui.js";

export function pipelineView(app) {
  const { me } = app;
  let data = null, owner = "", programme = "", held = null;
  const board = h("div", { class: "board" }), tools = h("div", { class: "row" });
  const root = h("div", { class: "screen" }, h("header", { class: "screen-head" }, h("div", {}, h("h1", {}, me.role === "counsellor" ? "My pipeline" : me.role === "lead" ? `${me.team} pipeline` : "Pipeline"),
    h("p", {}, me.role === "manager" ? "Totals only. Names stay with the counsellors and team leads." : "Drag a student to the next stage. Those waiting for you come first.")), tools), board);

  async function move(id, stage, from) {
    if (stage === from) return;
    const out = await act(null, () => post(`/api/students/${id}/move`, { stage }));
    if (out) toast(`Moved to ${me.stages[stage]}.`, { undo: () => act(null, () => post(`/api/students/${id}/move`, { stage: from })).then(load) });
    load();
  }
  function card(c, stage) {
    const line = c.waiting ? h("span", { class: "red" }, `Waiting ${short(now() - c.waiting)}`) : c.next_at ? h("span", { class: c.next_at < now() ? "red" : "" }, c.next_at < now() ? `Was due ${whenIn(c.next_at)}` : when(c.next_at)) : h("span", {}, "Nothing planned");
    const el = h("article", { class: "slip", draggable: me.role !== "manager", tabindex: "0", data: { id: c.id }, onclick: () => app.openStudent(c.id),
      ondragstart: (e) => { held = { id: c.id, stage }; e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", ""); el.classList.add("held"); }, ondragend: () => { held = null; el.classList.remove("held"); },
      onkeydown: (e) => {
        const names = data.columns.map((x) => x.stage), at = names.indexOf(stage);
        if (e.key === "Enter") app.openStudent(c.id);
        else if (e.key === "ArrowRight" && e.altKey && names[at + 1]) move(c.id, names[at + 1], stage);
        else if (e.key === "ArrowLeft" && e.altKey && names[at - 1]) move(c.id, names[at - 1], stage);
      } }, h("b", {}, c.name), h("span", {}, c.programme || "No programme"), line, me.role !== "counsellor" && h("small", {}, c.owner || "Unassigned"));
    return el;
  }
  function draw() {
    if (!data) return;
    const most = Math.max(...data.columns.map((c) => c.total), 1);
    fill(board, data.columns.map((col) => h("section", { class: "column", "aria-label": me.stages[col.stage],
      ondragover: (e) => { if (held) { e.preventDefault(); e.currentTarget.classList.add("over"); } }, ondragleave: (e) => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.classList.remove("over"); },
      ondrop: (e) => { e.preventDefault(); e.currentTarget.classList.remove("over"); if (held) move(held.id, col.stage, held.stage); } },
      h("h2", {}, me.stages[col.stage], h("b", {}, col.total)), h("div", { class: "level", css: { "--part": col.total / most } }),
      data.names_hidden ? h("ul", { class: "split-by" }, col.split.map((p) => h("li", {}, h("span", {}, p.programme), h("b", {}, p.n))), h("li", { class: col.waiting ? "red" : "soft" }, h("span", {}, "Waiting for a reply"), h("b", {}, col.waiting))) : h("div", { class: "slips" }, col.cards.map((c) => card(c, col.stage)), col.total > col.cards.length && h("p", { class: "soft" }, `${col.total - col.cards.length} more. Use Find to open one.`), !col.total && h("p", { class: "soft" }, "Nobody here yet")))));
  }
  async function load() {
    try {
      data = await post("/api/pipeline", { owner: owner || undefined, programme: programme || undefined }, { quiet: Boolean(data) });
      if (!tools.childElementCount) fill(tools, me.role !== "counsellor" && select([["", "All counsellors"], ...data.people.map((p) => [p.id, p.name])], "", { "aria-label": "Counsellor", onchange: (e) => { owner = e.target.value; load(); } }),
        select([["", "All programmes"], ...me.programmes.filter((p) => !me.team || p.level === me.team).map((p) => [p.id, p.name])], "", { "aria-label": "Programme", onchange: (e) => { programme = e.target.value; load(); } }));
      draw();
    } catch (error) { oops(error); }
  }
  let soon;
  const off = on("student", () => { clearTimeout(soon); soon = setTimeout(load, 400); });
  load();
  return { root, leave: () => { off(); clearTimeout(soon); } };
}
