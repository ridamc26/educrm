// Manager's overview: numbers, never names.
import { $, count, day, fill, h, rupees } from "/dom.js";
import { on, post } from "../api.js";
import { CHANNEL } from "../timeline.js";
import { oops, tabs } from "../ui.js";

const ABOUT = { fees: "Fees", hostel: "Hostel", scholarship: "Scholarships", deadline: "Last date", eligibility: "Who can apply", documents: "Documents", visit: "Campus visit", placements: "Placements", loan: "Education loan", duration: "Course length", other: "Something else" };
const NS = "http://www.w3.org/2000/svg";
function s(tag, props = {}, ...children) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(props)) k.startsWith("on") ? el.addEventListener(k.slice(2), v) : el.setAttribute(k, v);
  el.append(...children.filter(Boolean));
  return el;
}
const tip = h("div", { class: "tip", hidden: true });
function hover(el, text) {
  el.addEventListener("pointermove", (e) => { fill(tip, text); tip.hidden = false; if (!tip.isConnected) document.body.append(tip); tip.style.left = `${Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8)}px`; tip.style.top = `${e.clientY - tip.offsetHeight - 10}px`; });
  el.addEventListener("pointerleave", () => { tip.hidden = true; });
  return el;
}

function columns(values, since) { // enquiries per day
  const W = 640, H = 170, left = 30, base = 146, top = 12, most = Math.max(...values, 1), step = most <= 5 ? 1 : most <= 12 ? 4 : most <= 25 ? 5 : 10, peak = Math.ceil(most / step) * step, slot = (W - left) / values.length, w = Math.min(slot * 0.62, 24);
  const y = (v) => base - ((base - top) * v) / peak, svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": `Enquiries per day. Highest ${most}.` });
  for (let v = 0; v <= peak; v += step) svg.append(s("line", { x1: left, x2: W, y1: y(v), y2: y(v), class: v ? "grid" : "axis" }), s("text", { x: left - 8, y: y(v) + 4, class: "tick end" }, document.createTextNode(v)));
  values.forEach((v, i) => {
    const x = left + slot * i + (slot - w) / 2, date = since + i * 864e5, r = Math.min(4, w / 2, base - y(v));
    if (v) svg.append(s("path", { class: "col", d: `M${x} ${base}V${y(v) + r}q0 ${-r} ${r} ${-r}h${w - 2 * r}q${r} 0 ${r} ${r}V${base}z` }));
    svg.append(hover(s("rect", { x: left + slot * i, y: top, width: slot, height: base - top, class: "hit" }), `${day(date)}: ${count(v, "enquiry", "enquiries")}`));
    if (i % Math.ceil(values.length / 6) === 0) svg.append(s("text", { x: x + w / 2, y: H - 6, class: "tick mid" }, document.createTextNode(new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short" }).format(date))));
  });
  return svg;
}
const barRow = (name, value, part, label, note) => hover(h("div", { class: "bar-row", tabindex: "0", "aria-label": note }, h("span", {}, name), h("div", { class: "track" }, h("i", { css: { "--part": part } })), h("b", {}, label ?? value.toLocaleString("en-IN"))), note);

export function overviewView(app) {
  const { me } = app;
  let days = 30;
  const body = h("div", { class: "overview" });
  const root = h("div", { class: "screen" }, h("header", { class: "screen-head" }, h("div", {}, h("h1", {}, me.role === "lead" ? `${me.team} numbers` : "Overview"), h("p", {}, "Totals only. No student is named here.")), tabs([[7, "Last 7 days"], [30, "Last 30 days"]], days, (d) => { days = d; load(); })), body);

  function tile(label, value, note, tone = "") { return h("div", { class: "figure" }, h("span", {}, label), h("strong", {}, value), h("small", { class: tone }, note)); }
  function change(nowValue, before, lowerIsBetter) {
    if (!before || nowValue === null) return ["No earlier period to compare", ""];
    const part = Math.round((100 * (nowValue - before)) / before);
    if (!part) return ["Same as the period before", ""];
    return [`${Math.abs(part)}% ${part > 0 ? "more" : "less"} than the period before`.replace("less", lowerIsBetter ? "faster" : "fewer").replace("more", lowerIsBetter ? "slower" : "more"), (part > 0) === Boolean(lowerIsBetter) ? "red" : "green"];
  }
  function draw(d) {
    const [a, at] = change(d.enquiries, d.enquiries_before, false), [b, bt] = change(d.first_reply, d.first_reply_before, true);
    const spend = Object.values(d.spend).reduce((x, y) => x + y, 0) / 100, top = d.funnel[0].count || 1, src = Math.max(...d.sources.map((x) => x.enquiries), 1), ch = Math.max(...d.channels.map((x) => x.incoming + x.outgoing), 1);
    const enrolled = d.funnel.at(-1).count, asked = d.asked, most = Math.max(...asked.map((x) => x.count), 1);
    fill(body,
      h("section", { class: "figures" }, tile("Enquiries", d.enquiries.toLocaleString("en-IN"), d.enquiries_before ? a : `${(d.enquiries / days).toFixed(1)} a day`, d.enquiries_before ? at : ""), tile("Typical first reply", d.first_reply === null ? "None yet" : `${Math.round(d.first_reply)} min`, d.first_reply_before ? b : "Half were answered faster", d.first_reply_before ? bt : ""),
        tile(`Answered within ${d.target} min`, d.within === null ? "None yet" : `${d.within}%`, "of first replies"), tile("Waiting now", d.waiting, `${d.open.toLocaleString("en-IN")} open students`), tile("Enrolled", enrolled, `${Math.round((100 * enrolled) / top)}% of these enquiries`)),
      h("section", { class: "wide" }, h("h2", {}, "Enquiries per day"), columns(d.daily, d.since)),
      h("section", {}, h("h2", {}, "How far they got"), d.funnel.map((f, i) => barRow(me.stages[f.stage], f.count, f.count / top, null, `${me.stages[f.stage]}: ${f.count}${i ? `, ${Math.round((100 * f.count) / (d.funnel[i - 1].count || 1))}% of the stage before` : ""}`))),
      h("section", {}, h("h2", {}, "Where they came from"), d.sources.map((x) => barRow(me.sources[x.source] || x.source, x.enquiries, x.enquiries / src, null, `${me.sources[x.source] || x.source}: ${x.enquiries} enquiries, ${x.applied} applied (${Math.round((100 * x.applied) / x.enquiries)}%)`)), h("p", { class: "soft" }, "Hover for how many went on to apply.")),
      h("section", {}, h("h2", {}, "Conversations by channel"), d.channels.sort((x, y) => y.incoming + y.outgoing - x.incoming - x.outgoing).map((x) => barRow(CHANNEL[x.channel], x.incoming + x.outgoing, (x.incoming + x.outgoing) / ch, null, `${CHANNEL[x.channel]}: ${x.incoming} from students, ${x.outgoing} from the office`))),
      h("section", { class: "spend" }, h("h2", {}, "Message and call charges this month"), h("p", { class: "big-number" }, rupees(spend, 2)), h("p", {}, `${rupees(spend / Math.max(d.seats, 1), 2)} per counsellor, for ${count(d.seats, "counsellor")}. Before GST.`), me.demo && h("p", { class: "soft" }, "The demo has few messages. The cost sheet expects about \u20b9610 a seat, at 40 replies and 90 minutes of calls a day."),
        h("table", {}, h("tbody", {}, Object.entries(d.spend).map(([k, v]) => h("tr", {}, h("td", {}, CHANNEL[k]), h("td", { class: "num" }, rupees(v / 100, 2)))), h("tr", {}, h("td", {}, "Web chat, video, front desk"), h("td", { class: "num" }, "Free"))))),
      asked.length > 0 && h("section", { class: "wide" }, h("h2", {}, "What students ask about"), h("div", { class: "two" }, asked.slice(0, 12).map((x) => barRow(ABOUT[x.about] || x.about, x.count, x.count / most, null, `${ABOUT[x.about] || x.about}: asked ${count(x.count, "time")}, ${x.ready} had a ready answer`)))),
      asked.length > 0 && h("section", {}, h("h2", {}, "Questions with no answer yet"), d.unanswered.length ? h("ul", { class: "plain" }, d.unanswered.map((q) => h("li", {}, h("span", {}, q.text), q.asked_by > 1 && h("small", {}, count(q.asked_by, "student"))))) : h("p", {}, "None. Every question has a ready answer."),
        h("p", { class: "soft" }, `${Math.floor((100 * asked.reduce((n, x) => n + x.ready, 0)) / asked.reduce((n, x) => n + x.count, 0))}% of questions had a ready answer.`), h("a", { class: "link", href: "#/answers" }, "Open the answer book")));
  }
  async function load() { try { draw(await post("/api/overview", { days }, { quiet: Boolean($(".figures", body)) })); } catch (error) { oops(error); } }
  load();
  const timer = setInterval(load, 60000), off = on("student", () => { clearTimeout(load.soon); load.soon = setTimeout(load, 1500); });
  return { root, leave: () => { clearInterval(timer); clearTimeout(load.soon); off(); tip.remove(); } };
}
