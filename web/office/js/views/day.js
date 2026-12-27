// Counsellor's home: the queue on the left, the student on the right.
import { $, count, fill, h, icon, longDay, now, short, stepText } from "/dom.js";
import { get, on } from "../api.js";
import { StudentPage } from "../student.js";
import { oops } from "../ui.js";

const GROUPS = [["desk", "At the front desk"], ["waiting", "Waiting for you"], ["due", "Due today"], ["blocked", "Waiting on someone else"]];

export function dayView(app, id) {
  const { me } = app;
  const list = h("div", { class: "queue-list" }), top = h("header", {});
  const page = new StudentPage(me, { nextUp: () => {
    const next = data && [...data.desk, ...data.waiting, ...data.due].find((c) => c.id !== page.id);
    return next && { name: next.name, open: () => app.go("day", next.id) };
  } });
  const root = h("div", { class: "split" }, h("nav", { class: "queue", "aria-label": "My day", onkeydown: (e) => { if (e.key === "Escape") page.drawer(); } }, top, list), page.main, page.side);
  let data = null, order = [];

  function row(c, next) {
    const since = c.desk || c.waiting, late = c.waiting && now() - c.waiting > me.response_minutes * 6e4;
    return h("button", { type: "button", class: `queue-row${c.id === page.id ? " open" : ""}`, data: { id: c.id }, onclick: () => { page.drawer(); app.go("day", c.id); } },
      icon(c.desk ? "walkin" : c.do === "call" ? "call" : c.channel || { ask: "sms", answer: "alert" }[c.do] || "clock", 19),
      h("span", { class: "name" }, next ? h("span", { class: "mark" }, c.name) : c.name), since && h("span", { class: `wait${late ? " red" : ""}` }, short(now() - since)), h("span", { class: "why" }, stepText(c)));
  }

  function draw() {
    if (!data) return;
    if (page.built) page.drawStep();
    order = GROUPS.flatMap(([key]) => data[key]);
    const first = [...data.desk, ...data.waiting, ...data.due][0], left = data.counts.desk + data.counts.waiting + data.counts.due;
    fill(top, h("h1", {}, "My day"), h("p", {}, longDay(now())), h("p", { class: "soft" }, left ? `${count(left, "student")} to go. ` : "All caught up. ", `${count(data.done.replies, "message")} and ${count(data.done.calls, "call")} done today.`));
    const at = list.scrollTop, held = $(":focus-visible", list)?.dataset.id;
    fill(list, left || data.blocked.length ? GROUPS.map(([key, name]) => data[key].length ? h("section", {}, h("h2", {}, name, h("b", {}, data.counts[key])), data[key].map((c) => row(c, c.id === first?.id))) : null)
      : h("div", { class: "empty" }, h("h3", {}, "Nobody is waiting"), h("p", {}, "New students and replies appear here by themselves. Use Find to open anyone on your list.")));
    list.scrollTop = at;
    if (held) $(`[data-id="${held}"]`, list)?.focus({ preventScroll: true }); // someone using the keyboard keeps their place
  }

  async function load(quiet = true) {
    try { data = await get("/api/today", { quiet }); draw(); return data; } catch (error) { oops(error); return null; }
  }
  async function show(sid) {
    if (await page.open(sid)) draw(); else page.clear();
  }

  let timerId = setInterval(draw, 30000), soon = null;
  const offs = [on("student", (n) => { clearTimeout(soon); soon = setTimeout(load, 120); if (n.id === page.id) page.refresh(); if (n.why === "assigned" || n.created) app.hint(n); }), on("ticks", (n) => { if (n.id === page.id) page.refresh(); }), on("ready", () => load())];
  page.clear();
  load(false).then((d) => { if (id) show(id); else if (order[0] && d) app.go("day", ([...d.desk, ...d.waiting, ...d.due][0] || order[0]).id, true); });

  return {
    root, change: (sid) => { if (sid && sid !== page.id) show(sid); },
    keys: {
      n: () => { const at = order.findIndex((c) => c.id === page.id), next = order[at + 1] || order[0]; if (next) app.go("day", next.id); },
      p: () => { const at = order.findIndex((c) => c.id === page.id), prev = order[at - 1]; if (prev) app.go("day", prev.id); },
      c: () => $(".student-head .primary", root)?.click(), r: () => { page.words?.focus(); },
    },
    leave: () => { offs.forEach((off) => off()); clearInterval(timerId); clearTimeout(soon); },
  };
}
