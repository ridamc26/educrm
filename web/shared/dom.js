// Small helpers for building pages. Text is always added as text, never as HTML.
import { icon } from "/icons.js";
export { icon };

export function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "class") el.className = value;
    else if (key === "data") Object.assign(el.dataset, value);
    else if (key === "css") for (const [k, v] of Object.entries(value)) el.style.setProperty(k, v);
    else if (key in el && !["list", "form", "type", "role"].includes(key)) el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  add(el, children);
  return el;
}
function add(el, children) {
  for (const child of children.flat(3)) {
    if (child === undefined || child === null || child === false || child === "") continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}
export const $ = (selector, root = document) => root.querySelector(selector);
export function fill(el, ...children) { el.replaceChildren(); add(el, children); return el; }

// ---- time and money -------------------------------------------------------
let shift = 0; // server clock minus this computer's clock
export const setClock = (serverNow) => { shift = serverNow - Date.now(); };
export const now = () => Date.now() + shift;
const format = (options) => { const f = new Intl.DateTimeFormat("en-IN", options); return (ms) => f.format(ms); };
export const clock = (ms) => format({ hour: "numeric", minute: "2-digit", hour12: true })(ms).replace(/\s?([ap])\.?m\.?/i, (_, x) => ` ${x.toLowerCase()}m`);
export const day = format({ weekday: "short", day: "numeric", month: "short" });
export const longDay = format({ weekday: "long", day: "numeric", month: "long" });
const dayStart = (ms) => new Date(ms).setHours(0, 0, 0, 0);
export function dayName(ms) {
  const days = Math.round((dayStart(ms) - dayStart(now())) / 864e5);
  return days === 0 ? "Today" : days === -1 ? "Yesterday" : days === 1 ? "Tomorrow" : day(ms);
}
export const when = (ms) => `${dayName(ms)}, ${clock(ms)}`;
export const whenIn = (ms) => when(ms).replace(/^(Today|Yesterday|Tomorrow)/, (w) => w.toLowerCase()); // inside a sentence
export function short(ms) { // "8 min", "3 h", "2 d"
  const m = Math.max(0, Math.floor(ms / 6e4));
  return m < 1 ? "now" : m < 60 ? `${m} min` : m < 1440 ? `${Math.floor(m / 60)} h` : `${Math.floor(m / 1440)} d`;
}
export function ago(ms) { // "8 minutes", "3 hours": the same words as ago() in assist.py
  const m = Math.max(0, Math.floor(ms / 6e4)), [size, word] = m < 60 ? [1, "minute"] : m < 1440 ? [60, "hour"] : [1440, "day"];
  return m ? count(Math.floor(m / size), word) : "less than a minute";
}
export const stepText = (step) => (step.ago ? step.text.replace(step.ago, ago(now() - step.at)) : step.text); // still true when the screen has been open for an hour
export function length(seconds) {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const m = Math.floor(seconds / 60), s = Math.round(seconds % 60);
  return s ? `${m} min ${s} s` : `${m} min`;
}
export const timer = (ms) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
export const count = (n, one, many = `${one}s`) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
export const rupees = (n, places = 0) => `\u20b9${Number(n).toLocaleString("en-IN", { minimumFractionDigits: places, maximumFractionDigits: places })}`;

// ---- redaction bars ---------------------------------------------------------
export function bar(c) {
  if (c.kind === "whatsapp") return h("span", { class: "redacted" }, h("span", { class: "bar", css: { "--n": 8 }, role: "img", "aria-label": "number hidden" }));
  return h("span", { class: "redacted" }, c.first, h("span", { class: "bar", css: { "--n": Math.min(c.hidden, c.kind === "email" ? 5 : 6) }, role: "img", "aria-label": `${c.hidden} characters hidden` }), c.last);
}
// Numbers inside messages arrive already masked with dots; draw those as bars too.
export function withBars(text) {
  return text.split(/(\u2022{3,})/).map((part) => (part.startsWith("\u2022\u2022\u2022") ? h("span", { class: "bar", css: { "--n": 6 }, role: "img", "aria-label": "hidden" }) : part));
}
