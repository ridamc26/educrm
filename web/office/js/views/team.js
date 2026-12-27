// Team lead's floor: who is busy, who is late, and one step to move students.
import { count, fill, h, now, short, stepText } from "/dom.js";
import { get, on, post } from "../api.js";
import { act, empty, oops, select, toast } from "../ui.js";

export function teamView(app) {
  const { me } = app, picked = new Set();
  let data = null;
  const people = h("div", {}), late = h("div", {}), free = h("div", {}), top = h("p", {});
  const root = h("div", { class: "screen" }, h("header", { class: "screen-head" }, h("div", {}, h("h1", {}, me.role === "lead" ? me.team : "Counsellors"), top)), people, free, late);

  function table(list) {
    return h("div", { class: "table-wrap" }, h("table", { class: "floor" }, h("thead", {}, h("tr", {}, ["Counsellor", "Now", "Open students", "Waiting", "Over 15 min", "Due today", "Calls today", "Messages today", "First reply"].map((t, i) => h("th", { class: i > 2 ? "num" : "" }, t === "Over 15 min" ? `Over ${me.response_minutes} min` : t)))),
      h("tbody", {}, list.map((p) => h("tr", { class: p.on_duty ? "" : "off" }, h("td", {}, h("b", {}, p.name), h("small", {}, p.languages.join(", "))),
        h("td", {}, p.paused ? h("span", { class: "red" }, "Paused") : p.on_call ? "On a call" : p.online ? "Online" : h("span", { class: "soft" }, "Away"), h("button", { type: "button", class: "link block", onclick: async (e) => { await act(e.currentTarget, () => post(`/api/staff/${p.id}/duty`, { on: !p.on_duty }), p.on_duty ? `${p.name.split(" ")[0]} gets no new leads.` : `${p.name.split(" ")[0]} gets new leads again.`); load(); } }, p.on_duty ? "Stop new leads" : "Give new leads")),
        h("td", {}, h("div", { class: "meter", role: "img", "aria-label": `${p.open} of ${p.capacity}` }, h("i", { css: { "--part": Math.min(p.open / Math.max(p.capacity, 1), 1) } })), h("span", {}, `${p.open} of ${p.capacity}`)),
        h("td", { class: "num" }, p.waiting), h("td", { class: `num${p.late ? " red strong" : ""}` }, p.late), h("td", { class: "num" }, p.due), h("td", { class: "num" }, p.calls), h("td", { class: "num" }, p.replies), h("td", { class: "num" }, p.first_reply === null ? "" : `${Math.round(p.first_reply)} min`))))));
  }
  function lines(cards, key) {
    const bar = h("div", { class: "row wrap pick-bar" });
    const drawBar = () => {
      const mine = cards.filter((c) => picked.has(c.id)), to = select([["", "Best match"], ...data.people.map((p) => [p.id, p.name])], "", { "aria-label": "Move to" });
      fill(bar, mine.length ? [h("span", {}, `${count(mine.length, "student")} chosen. Give to`), to, h("button", { type: "button", class: "primary", onclick: async (e) => { const out = await act(e.currentTarget, () => post("/api/students/assign", { ids: mine.map((c) => c.id), to: Number(to.value) || null })); if (out) { toast(`${count(out.moved, "student")} moved.`); picked.clear(); load(); } } }, "Move")] : h("span", { class: "soft" }, "Tick students to move them."));
    };
    drawBar();
    return h("div", {}, bar, h("ul", { class: "lines", "aria-label": key }, cards.map((c) => h("li", {}, h("input", { type: "checkbox", checked: picked.has(c.id), "aria-label": `Choose ${c.name}`, onchange: (e) => { e.target.checked ? picked.add(c.id) : picked.delete(c.id); drawBar(); } }),
      h("button", { type: "button", class: "line", onclick: () => app.openStudent(c.id) }, h("b", {}, c.name), h("span", {}, c.programme || "No programme"), h("span", {}, c.owner || "Nobody"), h("span", { class: "grow" }, stepText(c)), c.waiting && h("span", { class: "red" }, short(now() - c.waiting)))))));
  }
  function draw() {
    if (!data) return;
    fill(top, data.late_total ? h("span", {}, h("span", { class: "mark" }, `${count(data.late_total, "student has", "students have")} waited more than ${me.response_minutes} minutes`)) : "Everyone has been answered in time.");
    const teams = [...new Set(data.people.map((p) => p.team))];
    fill(people, teams.map((t) => [teams.length > 1 && h("h2", {}, t), table(data.people.filter((p) => p.team === t))]));
    if (me.role !== "lead") { fill(free, data.unassigned_total ? h("p", {}, `${count(data.unassigned_total, "student")} without a counsellor.`) : null); fill(late); return; }
    fill(free, h("h2", {}, "Without a counsellor", h("b", {}, data.unassigned_total)), data.unassigned.length ? lines(data.unassigned, "Without a counsellor") : h("p", { class: "soft" }, "None. New leads are given out as they arrive."));
    fill(late, h("h2", {}, "Waiting too long", h("b", {}, data.late_total)), data.late.length ? lines(data.late, "Waiting too long") : empty("Nobody is waiting too long", `Everyone who wrote was answered within ${me.response_minutes} minutes.`));
  }
  async function load() { try { data = await get("/api/floor", { quiet: Boolean(data) }); draw(); } catch (error) { oops(error); } }
  let soon;
  const again = () => { clearTimeout(soon); soon = setTimeout(load, 500); };
  const offs = [on("student", again), on("floor", again)], timer = setInterval(load, 30000);
  load();
  return { root, leave: () => { offs.forEach((o) => o()); clearInterval(timer); clearTimeout(soon); } };
}
