// A student opened by a team lead or manager, or from search.
import { h } from "/dom.js";
import { on } from "../api.js";
import { StudentPage } from "../student.js";

export function studentView(app, id) {
  const page = new StudentPage(app.me);
  const root = h("div", { class: "split two" }, page.main, page.side);
  const timer = setInterval(() => { if (page.built) page.drawStep(); }, 30000);
  const offs = [on("student", (n) => { if (n.id === page.id) page.refresh(); }), on("ticks", (n) => { if (n.id === page.id) page.refresh(); })];
  page.clear();
  if (id) page.open(id).then((ok) => { if (!ok) page.clear("That student is not on your list."); });
  return { root, change: (sid) => { if (sid && sid !== page.id) page.open(sid); }, keys: { c: () => root.querySelector(".student-head .primary")?.click(), r: () => page.words?.focus() }, leave: () => { clearInterval(timer); offs.forEach((off) => off()); } };
}
