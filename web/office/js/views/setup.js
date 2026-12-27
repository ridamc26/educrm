// Set-up: how leads are shared, who works here, the programme sheet, and bringing a list in.
import { $, count, fill, h, rupees, whenIn } from "/dom.js";
import { get, post } from "../api.js";
import { act, confirmBox, dialog, field, oops, select, tabs } from "../ui.js";

const ROLE = { counsellor: "Counsellor", lead: "Team lead", manager: "Manager" };

export function setupView(app, tab = "sharing") {
  const strip = h("div", {}), body = h("div", { class: "setup" });
  const root = h("div", { class: "screen" }, h("header", { class: "screen-head" }, h("div", {}, h("h1", {}, "Set-up"), h("p", {}, "Who gets each student, who works here, and the facts that replies are built from."))), strip, body);
  const TABS = { sharing, people, programmes, list };
  const drawStrip = (key) => fill(strip, tabs([["sharing", "Sharing leads"], ["people", "People"], ["programmes", "Programmes"], ["list", "Bring in a list"]], key, (k) => app.go("setup", k)));
  const show = (key) => { const k = TABS[key] ? key : "sharing"; drawStrip(k); fill(body); TABS[k]().catch(oops); };

  async function sharing() {
    const [{ rules, recent }, floor] = await Promise.all([get("/api/rules"), get("/api/floor")]);
    const method = select([["room", "Whoever has the most room"], ["turns", "In turn, one after another"]], rules.method), language = h("input", { type: "checkbox", checked: rules.language }), present = h("input", { type: "checkbox", checked: rules.present }), pass = h("input", { type: "checkbox", checked: rules.pass_on }), back = h("input", { type: "checkbox", checked: rules.text_back }), minutes = h("input", { type: "number", min: 5, max: 600, value: rules.pass_minutes, class: "tiny", "aria-label": "Minutes" });
    fill(body, h("div", { class: "overview" },
      h("section", {}, h("h2", {}, "Rules"), h("form", { class: "stack", onsubmit: (e) => { e.preventDefault(); act($("button.primary", body), () => post("/api/rules", { method: method.value, language: language.checked, present: present.checked, pass_on: pass.checked, pass_minutes: Number(minutes.value), text_back: back.checked }), "Rules saved."); } },
        h("p", {}, "The programme decides the team. Inside the team:"), h("label", { class: "check" }, language, h("span", {}, "Prefer a counsellor who speaks the student's language")), h("label", { class: "check" }, present, h("span", {}, "Prefer someone who is signed in now")), field("Then give it to", method), h("label", { class: "check" }, pass, h("span", {}, "If nobody replies in ", minutes, " minutes, pass it to someone else")), h("label", { class: "check" }, back, h("span", {}, "If nobody answers a call, tell the student at once that somebody will ring back")), h("div", { class: "row" }, h("button", { class: "primary" }, "Save rules")))),
      h("section", {}, h("h2", {}, "Room for each counsellor"), h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Counsellor"), h("th", { class: "num" }, "Has now"), h("th", { class: "num" }, "At most"))), h("tbody", {}, floor.people.map((p) => h("tr", {}, h("td", {}, h("b", {}, p.name), h("small", {}, p.languages.join(", "))), h("td", { class: "num" }, p.open),
        h("td", { class: "num" }, h("input", { type: "number", class: "tiny", min: 0, max: 500, value: p.capacity, "aria-label": `Most students for ${p.name}`, onchange: (e) => act(null, () => post(`/api/staff/${p.id}/capacity`, { capacity: Number(e.target.value) }), "Saved.") }))))))),
      h("section", {}, h("h2", {}, "Latest, and why"), h("ul", { class: "plain" }, recent.map((r) => h("li", {}, h("span", {}, r.assigned_why), h("small", {}, whenIn(r.assigned_at))))))));
  }

  async function people() {
    const { people: all, teams } = await get("/api/people");
    const add = () => {
      const name = h("input", { type: "text", required: true, maxlength: 60 }), login = h("input", { type: "text", required: true, maxlength: 30, autocapitalize: "off", autocomplete: "off" }), role = select(Object.entries(ROLE), "counsellor", { onchange: () => { more.hidden = role.value === "manager"; } }), team = select(teams.map((t) => [t.id, t.name]), teams[0]?.id), password = h("input", { type: "password", required: true, minlength: 10, autocomplete: "new-password" }), phone = h("input", { type: "text", inputmode: "numeric", maxlength: 16, autocomplete: "off" });
      const speaks = app.me.languages.map((l) => ({ l, box: h("input", { type: "checkbox", checked: l === "English" }) })), more = h("div", { class: "stack" }, field("Team", team), h("div", { class: "field" }, h("label", {}, "Languages"), h("div", { class: "ticks" }, speaks.map(({ l, box }) => h("label", { class: "check" }, box, l)))));
      const box = dialog("Add a person", h("form", { class: "stack", onsubmit: async (e) => { e.preventDefault(); if (await act($("button.primary", box), () => post("/api/people", { name: name.value, login: login.value, role: role.value, team_id: Number(team.value), password: password.value, languages: speaks.filter((s) => s.box.checked).map((s) => s.l), extension: phone.value }), "Added.")) { box.close(); people(); } } },
        field("Name", name), h("div", { class: "pair" }, field("Sign-in name", login), field("Role", role)), more, h("div", { class: "pair" }, field("First password", password, "At least 10 characters. Give it to them in person."), field("Desk phone extension", phone, "Leave blank if they make no calls.")), h("div", { class: "row end" }, h("button", { class: "primary" }, "Add person"))));
    };
    const newPassword = (p) => { const password = h("input", { type: "password", required: true, minlength: 10, autocomplete: "new-password" }); const box = dialog(`New password for ${p.name}`, h("form", { class: "stack", onsubmit: async (e) => { e.preventDefault(); if (await act($("button.primary", box), () => post(`/api/people/${p.id}`, { password: password.value }), "Password changed.")) box.close(); } }, field("New password", password, "At least 10 characters. They are signed out everywhere."), h("div", { class: "row end" }, h("button", { class: "primary" }, "Change password")))); };
    const close = async (p) => { if (p.active && !(await confirmBox(`Close ${p.name}'s account?`, `${p.name.split(" ")[0]} is signed out at once and cannot sign in again. ${p.open ? `Move their ${count(p.open, "open student")} to someone else on the Team screen.` : ""}`, "Close account", { danger: true }))) return; await act(null, () => post(`/api/people/${p.id}`, { active: !p.active }), p.active ? "Account closed." : "Account opened again."); people(); };
    fill(body, h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Name", "Role", "Team", "Languages", "Desk phone", "Open students", ""].map((t, i) => h("th", { class: i === 5 ? "num" : "" }, t)))), h("tbody", {}, all.map((p) => h("tr", { class: p.active ? "" : "off" }, h("td", {}, h("b", {}, p.name), h("small", {}, `Signs in as ${p.login}`)), h("td", {}, ROLE[p.role]), h("td", {}, p.team || "All"), h("td", {}, p.languages.join(", ")), h("td", {}, p.role === "counsellor" && h("input", { type: "text", inputmode: "numeric", class: "tiny", maxlength: 16, value: p.extension, "aria-label": `Desk phone for ${p.name}`, onchange: (e) => act(null, () => post(`/api/people/${p.id}`, { extension: e.target.value }), "Saved.") })), h("td", { class: "num" }, p.role === "counsellor" ? p.open : ""),
      h("td", { class: "num" }, h("div", { class: "row end" }, h("button", { type: "button", class: "link", onclick: () => newPassword(p) }, "New password"), !p.you && h("button", { type: "button", class: `link${p.active ? " danger-text" : ""}`, onclick: () => close(p) }, p.active ? "Close account" : "Open again")))))))), h("button", { type: "button", class: "primary", onclick: add }, "Add a person"));
  }

  async function programmes() {
    const { programmes: all } = await get("/api/programmes");
    const edit = (p = { level: "Undergraduate" }) => {
      const input = (key, type = "text", props = {}) => h("input", { type, value: p[key] ?? "", required: true, ...props }), f = { name: input("name"), fee: input("fee", "number", { min: 0 }), hostel: input("hostel", "number", { min: 0 }), deadline: input("deadline", "date"), starts: input("starts", "date"), duration: input("duration"), eligibility: input("eligibility"), scholarship: input("scholarship") }, level = select([["Undergraduate", "Undergraduate"], ["Postgraduate", "Postgraduate"]], p.level);
      const box = dialog(p.id ? p.name : "Add a programme", h("form", { class: "stack", onsubmit: async (e) => { e.preventDefault(); const values = { level: level.value, ...Object.fromEntries(Object.entries(f).map(([k, el]) => [k, el.value])) }; if (await act($("button.primary", box), () => post(p.id ? `/api/programmes/${p.id}` : "/api/programmes", values), "Saved. New drafts use it straight away.")) { box.close(); programmes(); } } },
        h("div", { class: "pair" }, field("Name", f.name), field("Level", level)), h("div", { class: "pair" }, field("Fee a year, in rupees", f.fee), field("Hostel a year, in rupees, meals included", f.hostel)), h("div", { class: "pair" }, field("Last date to apply", f.deadline), field("Classes start", f.starts)), field("Length", f.duration), field("Who can apply", f.eligibility), field("Scholarship", f.scholarship), h("div", { class: "row end" }, h("button", { class: "primary" }, "Save"))), { wide: true });
    };
    fill(body, h("p", { class: "lead" }, "Drafts and templates take every fee and date from this sheet, so a wrong figure is corrected in one place."), h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Programme", "Fee a year", "Hostel a year", "Last date", "Who can apply", ""].map((t, i) => h("th", { class: i === 1 || i === 2 ? "num" : "" }, t)))), h("tbody", {}, all.map((p) => h("tr", {}, h("td", {}, h("b", {}, p.name), h("small", {}, `${p.level}, ${p.duration}`)), h("td", { class: "num" }, rupees(p.fee)), h("td", { class: "num" }, rupees(p.hostel)), h("td", {}, new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric" }).format(new Date(p.deadline))), h("td", {}, p.eligibility), h("td", { class: "num" }, h("button", { type: "button", class: "link", onclick: () => edit(p) }, "Edit"))))))), h("button", { type: "button", class: "primary", onclick: () => edit() }, "Add a programme"));
  }

  async function list() {
    const text = h("textarea", { rows: 8, spellcheck: false, placeholder: "Name, Mobile, City, Programme, Consent\nAsha Rao, 98xxxxxxxx, Mysuru, MBA, yes" }), source = select([["fair", "Education fair"], ["import", "Another list"]], "fair"), out = h("div", { "aria-live": "polite" }), file = h("input", { type: "file", accept: ".csv,.txt", onchange: async () => { if (file.files[0]) text.value = await file.files[0].text(); } });
    fill(body, h("p", { class: "lead" }, "Paste rows or choose a CSV file, up to 500 students. Numbers are hidden as they arrive, and nobody can take the list out again."), h("div", { class: "stack narrow" }, field("Rows", text), h("div", { class: "pair" }, field("Where from", source), field("Or choose a file", file)), h("div", { class: "row" }, h("button", { type: "button", class: "primary", onclick: async (e) => {
      const r = await act(e.currentTarget, () => post("/api/import", { text: text.value, source: source.value }));
      if (!r) return;
      text.value = "";
      file.value = "";
      fill(out, h("p", {}, h("b", {}, `${count(r.taken, "student is", "students are")} in.`), " New ones have been shared out. Anyone already here keeps their counsellor."), r.problem_total ? h("p", { class: "red" }, `${count(r.problem_total, "row was", "rows were")} skipped: ${r.problems.slice(0, 5).map((p) => `line ${p.line}`).join(", ")}. The number or address is not valid.`) : null);
    } }, "Import")), out));
  }
  show(tab);
  return { root, change: (next) => show(next || "sharing"), leave: () => {} };
}
