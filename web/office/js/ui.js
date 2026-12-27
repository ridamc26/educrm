// Pieces used on every screen: messages, dialogs, menus and errors.
import { $, fill, h, icon, now } from "/dom.js";

export function toast(message, { undo, open, bad = false } = {}) {
  const el = h("div", { class: `toast${bad ? " toast-bad" : ""}` }, icon(bad ? "alert" : "check", 18), h("span", {}, message),
    undo && h("button", { class: "link", type: "button", onclick: () => { el.remove(); undo(); } }, "Undo"),
    open && h("button", { class: "link", type: "button", onclick: () => { el.remove(); open(); } }, "Open"));
  const all = $("#toasts");
  all.append(el);
  if (all.showPopover) { if (all.matches(":popover-open")) all.hidePopover(); all.showPopover(); } // above an open dialog
  setTimeout(() => el.remove(), bad ? 7000 : undo || open ? 6000 : 3500);
}
export const oops = (error) => { if (!["SIGN_IN", "LOCKED", "FROZEN"].includes(error.code)) toast(error.message || "Something went wrong. Try again.", { bad: true }); };

// Run an action from a button: disable it while it works, and show what went wrong.
export async function act(button, work, done) {
  if (button) button.disabled = true;
  try {
    const out = await work();
    if (done) toast(done);
    return out;
  } catch (error) { oops(error); return undefined; } finally { if (button) button.disabled = false; }
}

export function dialog(title, body, { wide = false, onclose } = {}) {
  const box = h("dialog", { class: wide ? "wide" : "", "aria-label": title },
    h("header", {}, h("h2", {}, title), h("button", { class: "quiet square", type: "button", "aria-label": "Close", onclick: () => box.close() }, icon("cross"))), body);
  box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
  box.addEventListener("close", () => { box.remove(); onclose?.(); });
  document.body.append(box);
  box.showModal();
  return box;
}
export function confirmBox(title, text, yes, { danger = false } = {}) {
  return new Promise((resolve) => {
    let answer = false;
    const box = dialog(title, h("div", { class: "stack" }, h("p", {}, text), h("div", { class: "row end" },
      h("button", { type: "button", onclick: () => box.close() }, "Cancel"),
      h("button", { type: "button", class: danger ? "danger" : "primary", onclick: () => { answer = true; box.close(); } }, yes))), { onclose: () => resolve(answer) });
  });
}

export function menu(button, items) {
  $(".menu")?.remove();
  const box = h("div", { class: "menu", role: "menu" }, items.filter(Boolean).map((item) =>
    h("button", { type: "button", role: "menuitem", class: item.danger ? "danger-text" : "", onclick: () => { close(); item.act(); } }, icon(item.icon || "more", 18), item.text)));
  const place = button.getBoundingClientRect();
  document.body.append(box);
  box.style.top = `${Math.min(place.bottom + 6, innerHeight - box.offsetHeight - 8)}px`;
  box.style.left = `${Math.max(8, Math.min(place.right - box.offsetWidth, innerWidth - box.offsetWidth - 8))}px`;
  $("button", box)?.focus();
  const away = (e) => { if (!box.contains(e.target)) close(); };
  const keys = (e) => {
    const all = [...box.querySelectorAll("button")], at = all.indexOf(document.activeElement);
    if (e.key === "Escape") { close(); button.focus(); } else if (e.key === "ArrowDown") { e.preventDefault(); all[(at + 1) % all.length].focus(); } else if (e.key === "ArrowUp") { e.preventDefault(); all[(at - 1 + all.length) % all.length].focus(); }
  };
  function close() { box.remove(); removeEventListener("pointerdown", away, true); removeEventListener("keydown", keys, true); }
  setTimeout(() => { addEventListener("pointerdown", away, true); addEventListener("keydown", keys, true); });
}

export function field(label, control, hint) {
  const id = control.id || (control.id = `f${Math.random().toString(36).slice(2, 9)}`);
  return h("div", { class: "field" }, h("label", { for: id }, label), control, hint && h("small", {}, hint));
}
export function select(options, value, props = {}) {
  const el = h("select", props, options.map(([v, text]) => h("option", { value: v }, text)));
  el.value = value ?? "";
  return el;
}
export function tabs(items, chosen, onpick) {
  const el = h("div", { class: "tabs", role: "tablist" });
  const draw = () => fill(el, items.map(([key, text, mark]) => h("button", { type: "button", role: "tab", "aria-selected": String(key === chosen), onclick: () => { chosen = key; draw(); onpick(key); } }, text, mark ? h("b", {}, mark) : null)));
  draw();
  return el;
}
export const empty = (title, text, action) => h("div", { class: "empty" }, h("h3", {}, title), h("p", {}, text), action);

// ---- follow-up times ----------------------------------------------------------
export const dayAt = (days, hour) => { const d = new Date(now()); d.setDate(d.getDate() + days); d.setHours(hour, 0, 0, 0); return d.getTime(); };
export function nextTimes() {
  const later = [["Tomorrow 11 am", dayAt(1, 11)], ["In 3 days", dayAt(3, 11)], ["Next week", dayAt(7, 11)]];
  return new Date(now()).getHours() < 16 ? [["Today 5 pm", dayAt(0, 17)], ...later] : later;
}
