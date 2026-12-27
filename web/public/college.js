import { $, fill, h } from "/dom.js";
import { chat } from "/chat.js";
import { detailsForm } from "/form.js";
import { open } from "/open.js";

// Fallen jacaranda blossom along the edge of the page: a still drawing, made once.
function blossom(canvas) {
  const w = canvas.offsetWidth, tall = canvas.offsetHeight, scale = devicePixelRatio || 1, c = canvas.getContext("2d");
  canvas.width = w * scale;
  canvas.height = tall * scale;
  c.scale(scale, scale);
  let seed = 7;
  const random = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  const colours = ["#8a79d1", "#a598e0", "#6f5dbb", "#c4bbee"];
  for (let i = 0; i < Math.min(420, w * 0.42); i += 1) {
    const x = w - Math.pow(random(), 1.5) * w * (w > 1180 ? 0.5 : w > 860 ? 0.34 : 0.25), y = random() * tall, size = 3 + random() * 9;
    c.save();
    c.translate(x, y);
    c.rotate(random() * 6.3);
    c.fillStyle = colours[Math.floor(random() * colours.length)];
    c.globalAlpha = 0.55 + random() * 0.45;
    for (let k = 0; k < 5; k += 1) { c.rotate(1.2566); c.beginPath(); c.ellipse(0, -size * 0.62, size * 0.36, size * 0.62, 0, 0, 7); c.fill(); }
    c.globalAlpha = 1;
    c.fillStyle = "#fff";
    c.beginPath(); c.arc(0, 0, size * 0.2, 0, 7); c.fill();
    c.restore();
  }
}
blossom($("#blossom"));
let resize;
addEventListener("resize", () => { clearTimeout(resize); resize = setTimeout(() => blossom($("#blossom")), 200); });

const { programmes, institute } = await open("/open/programmes");
$("#institute").textContent = institute;
const date = (iso) => new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "long" }).format(new Date(iso));
fill($("#list"), ["Undergraduate", "Postgraduate"].map((level) => h("div", {}, h("h3", {}, level === "Undergraduate" ? "After class 12" : "After a degree"), h("ul", {}, programmes.filter((p) => p.level === level).map((p) => h("li", {}, h("b", {}, p.name), h("span", {}, p.duration), h("span", {}, `You need ${p.eligibility}`), h("span", {}, `Apply by ${date(p.deadline)}`)))))));
const box = $("#form");
const draw = () => fill(box, detailsForm({ programmes, button: "Ask us", message: true, onsend: async (details) => {
  const out = await open("/open/enquiry", details);
  fill(box, h("div", { class: "thanks" }, h("h3", {}, "Thank you, we have your question"), h("p", {}, out.parent ? "We have sent your parent a message with a link. A counsellor writes to you as soon as they agree." : "A counsellor will call or message you shortly."), h("button", { type: "button", class: "button", onclick: draw }, "Ask something else")));
} }));
draw();
chat($("#chat"), programmes);
