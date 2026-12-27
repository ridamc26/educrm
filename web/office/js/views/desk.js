// Front desk: a walk-in is matched by the number they say, and their counsellor is told.
import { $, bar, count, fill, h, now, short } from "/dom.js";
import { get, on, post } from "../api.js";
import { act, field, oops, select } from "../ui.js";

function masked(input) { // shown only while it is being typed
  input.addEventListener("blur", () => input.classList.toggle("masked", Boolean(input.value)));
  input.addEventListener("focus", () => input.classList.remove("masked"));
  return input;
}

export function deskView(app) {
  const { me } = app;
  const phone = masked(h("input", { type: "tel", inputmode: "numeric", autocomplete: "off", required: true, class: "big", placeholder: "10-digit mobile number", oninput: () => { phone.value = phone.value.replace(/[^\d+ -]/g, ""); } }));
  const name = h("input", { type: "text", autocomplete: "off", required: true, maxlength: 60 }), reason = h("input", { type: "text", maxlength: 200, placeholder: "For example: wants to see the hostel" });
  const programme = select([["", "Not sure yet"], ...me.programmes.map((p) => [p.id, p.name])], ""), age = select([["yes", "18 or older"], ["no", "Under 18"]], "yes", { onchange: () => { parent.hidden = age.value === "yes"; } });
  const parentPhone = masked(h("input", { type: "tel", autocomplete: "off" })), parent = field("Parent's mobile number", parentPhone, "We ask the parent before contacting the student.");
  parent.hidden = true;
  const result = h("div", { class: "ticket", "aria-live": "polite" }), waiting = h("div", {});
  const form = h("form", { class: "stack desk-form", onsubmit: async (e) => {
    e.preventDefault();
    const out = await act($("button.primary", form), () => post("/api/visits", { phone: phone.value, name: name.value, reason: reason.value, programme_id: Number(programme.value) || null, adult: age.value === "yes", parent_phone: parentPhone.value }));
    if (!out) return;
    fill(result, h("p", { class: "number" }, out.number), h("div", {}, h("h3", {}, out.name), h("p", {}, out.created ? "New student. " : "Already with us. ", out.owner ? `${out.owner.split(" ")[0]} has been told.` : "Nobody is free yet, so the team lead has been told."), h("p", { class: "soft" }, out.contacts.map(bar))));
    form.reset();
    parent.hidden = true;
    phone.focus();
    load();
  } }, field("Mobile number", phone, "Ask the visitor to say it. It is hidden when you leave the box, and nobody can read it back once they are checked in."), field("Name", name), field("What brings them in?", reason), h("div", { class: "pair" }, field("Programme", programme), field("Age", age)), parent, h("button", { class: "primary large" }, "Check in"));
  const root = h("div", { class: "screen desk" }, h("header", { class: "screen-head" }, h("div", {}, h("h1", {}, "Front desk"), h("p", {}, "Check in a visitor. Their counsellor is told straight away."))), h("div", { class: "desk-grid" }, form, h("div", { class: "stack" }, result, waiting)));

  async function load() {
    try {
      const d = await get("/api/visits", { quiet: true });
      fill(waiting, h("h2", {}, "At the desk now"), d.waiting.length ? h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Visitor"), h("th", {}, "Counsellor"), h("th", { class: "num" }, "Waiting"))), h("tbody", {}, d.waiting.map((v) => h("tr", {}, h("td", {}, h("b", {}, v.name)), h("td", {}, v.owner || "Not assigned"), h("td", { class: "num" }, short(now() - v.since)))))) : h("p", { class: "soft" }, "Nobody is waiting."), h("p", { class: "soft" }, `${count(d.today, "visitor")} today.`));
    } catch (error) { oops(error); }
  }
  load();
  const timer = setInterval(load, 20000), off = on("student", load);
  setTimeout(() => phone.focus());
  return { root, leave: () => { clearInterval(timer); off(); } };
}
