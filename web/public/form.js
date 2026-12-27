// The details a visitor gives before writing to us, with a parent's number if they are under 18.
import { fill, h } from "/dom.js";

export function detailsForm({ programmes, chosen, button, message, onsend }) {
  const id = Math.random().toString(36).slice(2, 7), field = (key, text, control, hint) => h("div", { class: "field", data: { key } }, h("label", { for: `${id}${key}` }, text), Object.assign(control, { id: `${id}${key}` }), hint && h("small", {}, hint));
  const name = h("input", { type: "text", autocomplete: "name", required: true, maxlength: 60 }), phone = h("input", { type: "tel", inputmode: "numeric", autocomplete: "tel-national", required: true, placeholder: "10 digits" }), city = h("input", { type: "text", autocomplete: "address-level2", maxlength: 40 });
  const programme = h("select", {}, h("option", { value: "" }, "Not sure yet"), programmes.map((p) => h("option", { value: p.id }, p.name))), ask = message && h("textarea", { rows: 3, maxlength: 800 });
  if (chosen) programme.value = chosen;
  const adult = h("input", { type: "radio", name: `${id}age`, value: "yes", required: true }), minor = h("input", { type: "radio", name: `${id}age`, value: "no" }), parentName = h("input", { type: "text", maxlength: 60 }), parentPhone = h("input", { type: "tel", inputmode: "numeric", placeholder: "10 digits" });
  const agree = h("input", { type: "checkbox", required: true }), wrong = h("p", { class: "wrong", role: "alert" }), send = h("button", { class: "button" }, button);
  const parent = h("div", { class: "parent", hidden: true }, h("p", {}, "You are under 18, so we ask a parent before we reply. They get one message with a link."), field("parent_name", "Parent's name", parentName), field("parent_phone", "Parent's mobile number", parentPhone));
  const show = () => { parent.hidden = !minor.checked; parentPhone.required = minor.checked; };
  adult.addEventListener("change", show);
  minor.addEventListener("change", show);
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault();
    send.disabled = true;
    fill(wrong);
    form.querySelectorAll(".bad").forEach((el) => el.classList.remove("bad"));
    try {
      await onsend({ name: name.value, phone: phone.value, city: city.value, programme_id: Number(programme.value) || null, message: ask?.value || "", adult: adult.checked, parent_name: parentName.value, parent_phone: parentPhone.value, consent: agree.checked });
    } catch (error) {
      fill(wrong, error.message);
      const spot = form.querySelector(`[data-key="${error.field}"]`);
      spot?.classList.add("bad");
      spot?.querySelector("input")?.focus();
    } finally { send.disabled = false; }
  } }, field("name", "Your name", name), field("phone", "Mobile number", phone), message && field("city", "City", city), field("programme_id", "Programme", programme),
    h("fieldset", {}, h("legend", {}, "Are you 18 or older?"), h("label", {}, adult, "Yes"), h("label", {}, minor, "No")), parent, ask && field("message", "Your question", ask),
    h("label", { class: "agree" }, agree, h("span", {}, "You may contact me about admission by phone, WhatsApp, SMS and email.")), wrong, send);
  return form;
}
