// Security centre: what was refused, which computers may open EduCRM, and proof.
import { $, clock, count, dayName, fill, h, icon, now, when, whenIn } from "/dom.js";
import { ask, get, on, post } from "../api.js";
import { act, confirmBox, empty, field, oops, select, tabs, toast } from "../ui.js";

const REFUSED = { OUTSIDE_OFFICE: "outside the office network", DEVICE_NOT_REGISTERED: "computer not registered", DEVICE_WAITING: "computer not approved yet", BAD_PROOF: "request not signed by this computer", REPLAYED: "request sent twice", CLOCK: "request too old", OTHER_DEVICE: "sign-in copied from another computer", KEY_COPIED: "computer's key in use at two addresses", WRONG_PASSWORD: "wrong password", TRY_LATER: "too many wrong passwords", NOT_YOURS: "student not on their list", NOT_ALLOWED: "not part of their role", EXPORT_BLOCKED: "tried to export student data", GUESSING: "tried one phone number after another", FROZEN: "access paused", CONTACT_BLOCKED: "tried to share a personal contact", FORGED_MESSAGE: "forged message at the public door" };
const VIA = { whatsapp: "WhatsApp", sms: "SMS", email: "email", webchat: "web chat", call: "phone", video: "video", website: "the website", walkin: "the front desk" };

function plain(e) {
  const d = e.detail, s = e.student || "a student";
  const says = {
    "student.viewed": `opened ${s}'s record${d.why ? `. Reason: ${d.why}` : ""}`, "list.viewed": `saw ${count(d.students?.length || 0, "name")} on ${d.screen}`, "message.sent": `messaged ${s} by ${VIA[d.channel] || d.channel}`, "message.received": `took in a message from ${s} by ${VIA[d.channel] || d.channel}`,
    "message.blocked": `was stopped from sending a ${d.found} to ${s}`, "message.failed": `could not deliver a message to ${s}`, "call.started": `called ${s}`, "call.received": `took in a call from ${s}`, "call.answered": `answered ${s}'s call`, "call.closed": `closed the call with ${s}: ${d.outcome}`, "video.invited": `sent ${s} a video link`,
    signin: "signed in", signout: "signed out", "signin.failed": "entered a wrong password", "session.locked": d.idle ? "was locked after a quiet spell" : "locked the screen", "session.unlocked": "unlocked the screen", refused: `was refused: ${REFUSED[d.code] || d.code}`,
    "device.registered": d.setup_link ? "registered this computer with a setup link" : "approved a computer", "device.asked": "asked to register this computer", "device.removed": "removed a computer", "network.added": `added the network ${d.network}`, "network.removed": `removed the network ${d.network}`,
    "student.added": `added ${s}, from ${VIA[d.source] || d.source}`, "student.assigned": `gave ${s} to a counsellor`, "student.moved": `moved ${s} to ${d.stage}`, "student.planned": `planned a follow-up with ${s}`, "student.changed": `changed ${s}'s ${(d.fields || []).join(", ") || "details"}`, "student.erased": "erased a student's details", "student.copy_sent": `sent ${s} a copy of their data`, "student.copy_opened": `showed ${s} their own copy`,
    "consent.given": `recorded that ${s} agreed to be contacted`, "consent.asked": `asked for permission to contact ${s}`, "consent.refused": `recorded that ${s} said no`, "consent.withdrawn": `recorded that ${s} asked us to stop`, "access.paused": `was paused after opening ${d.records} records in ${d.minutes} minutes`, "access.resumed": "resumed someone's access",
    "note.added": `wrote a note about ${s}`, "number.tried": "looked up a number that is not on their list", "desk.number": "looked up a visitor's number", "contact.added": `added a contact to ${s}`, "visit.checked_in": `checked in ${s} at the front desk`, "visit.met": `met ${s} at the front desk`, "chat.checked": `confirmed ${s}'s chat by code`, "log.checked": "checked the log", "breakin.run": "ran the break-in test", "exposure.checked": `checked who to tell: ${count((d.opened || 0) + (d.listed || 0), "student")}`, "list.imported": `brought in a list of ${d.rows ?? d.added}`, "backup.made": "wrote an encrypted backup", "assignment.changed": "changed how leads are shared", "staff.duty": d.on ? "turned on new leads for someone" : "turned off new leads for someone", "staff.capacity": "changed someone's limit", "staff.added": `added a ${d.role === "lead" ? "team lead" : d.role}`, "staff.changed": d.password ? "set a new password for someone" : d.active === false ? "closed someone's account" : "changed someone's account", "programme.saved": "changed the programme sheet", "question.settled": `marked a question from ${s} as answered`, "answer.added": d.approved ? "added an answer for every student" : "wrote an answer for a lead to check", "answer.approved": "approved an answer", "answer.changed": "changed an answer", "answer.removed": "removed an answer", "alert.closed": "closed an alert",
  };
  return says[e.action] || e.action;
}

// The break-in test opens dozens of throwaway records; show those as one line.
function folded(entries) {
  const out = [];
  for (const e of entries) {
    const last = out.at(-1), test = e.action === "student.viewed" && !e.student;
    if (test && last?.many && last.who === e.who) last.many += 1; else out.push(test ? { ...e, many: 1 } : e);
  }
  return out;
}

export function securityView(app, tab = "now") {
  const body = h("div", { class: "security" }), strip = h("div", {});
  const root = h("div", { class: "screen" }, h("header", { class: "screen-head" }, h("div", {}, h("h1", {}, "Security"), h("p", {}, "Only registered computers on the office network open student data, and every view is logged."))), strip, body);
  let data = null, current = tab;
  const TABS = { now: drawNow, computers: drawComputers, network: drawNetwork, log: drawLog, test: drawTest, lost: drawLost };
  const drawStrip = () => {
    const waiting = data?.devices.filter((d) => d.status === "waiting").length;
    fill(strip, tabs([["now", "Needs attention", data?.alerts.length || null], ["computers", "Computers", waiting || null], ["network", "Office network"], ["log", "Log"], ["test", "Break-in test"], ["lost", "Lost computer"]], current, (k) => app.go("security", k)));
  };

  function drawNow() {
    const t = data.today, waiting = data.devices.filter((d) => d.status === "waiting");
    fill(body, h("section", { class: "figures" }, [["Records opened today", t.views], ["Refused today", t.refused], ["Personal contacts blocked today", t.blocked], ["Registered computers", data.devices.length - waiting.length]].map(([a, b]) => h("div", { class: "figure" }, h("span", {}, a), h("strong", {}, b)))),
      waiting.map(waitingCard),
      data.paused.map((p) => h("article", { class: "alert" }, icon("lock", 22), h("div", {}, h("h3", {}, `${p.name}'s access is paused`), h("p", {}, `More than ${data.limits.views} different records were opened in ${data.limits.minutes} minutes. Talk to them before you resume.`)), h("button", { type: "button", onclick: (e) => act(e.currentTarget, () => post(`/api/security/staff/${p.id}/resume`), "Access resumed.").then(load) }, "Resume access"))),
      data.alerts.map((a) => h("article", { class: "alert" }, icon("alert", 22), h("div", {}, h("h3", {}, a.title), h("p", {}, source(a), `Last tried ${whenIn(a.at)}.`)), h("button", { type: "button", onclick: (e) => act(e.currentTarget, () => post(`/api/security/alerts/${a.id}/close`)).then(load) }, "Done"))),
      !data.alerts.length && !data.paused.length && !waiting.length && empty("Nothing needs you", "Refused attempts and new computers appear here as they happen."),
      h("section", { class: "backup" }, h("p", {}, data.backup.last ? `Last encrypted backup ${whenIn(data.backup.last)}. ` : "No backup yet. ", data.backup.own_drive ? "" : "Backups are kept on this computer, so also set a backup drive in case the disk fails."),
        h("button", { type: "button", onclick: async (e) => { const out = await act(e.currentTarget, () => post("/api/security/backup")); if (out) { toast(`Encrypted backup saved, ${(out.bytes / 1e6).toFixed(1)} MB.`); load(); } } }, "Back up now")));
  }
  const source = (a) => { const who = [a.person, a.device && `on ${a.device}`, a.ip && `from ${a.ip}`].filter(Boolean).join(" "), times = a.times > 1 ? `${a.times} times` : ""; return who || times ? `${[who, times].filter(Boolean).join(", ")}. ` : ""; };
  const waitingCard = (d) => h("article", { class: "alert new" }, icon("computer", 22), h("div", {}, h("h3", {}, `${d.label} wants to join`), h("p", {}, `${d.browser}, from ${d.last_ip}. Approve it only if its screen shows this code:`), h("p", { class: "code" }, `${d.code.slice(0, 3)} ${d.code.slice(3)}`)),
    h("div", { class: "row" }, h("button", { type: "button", onclick: (e) => decide(e, d.id, false) }, "Refuse"), h("button", { type: "button", class: "primary", onclick: (e) => decide(e, d.id, true) }, "Approve")));
  async function decide(e, id, approve) { await act(e.currentTarget, () => post(`/api/security/devices/${id}`, { approve }), approve ? "Computer approved." : "Computer refused."); load(); }

  function drawComputers() {
    const waiting = data.devices.filter((d) => d.status === "waiting"), rest = data.devices.filter((d) => d.status === "registered");
    fill(body, waiting.map(waitingCard), h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, ["Computer", "Browser", "Last used", "Address", ""].map((x) => h("th", {}, x)))), h("tbody", {}, rest.map((d) => h("tr", {}, h("td", {}, h("b", {}, d.label), d.this && h("small", {}, "You are using this one")), h("td", {}, d.browser || ""), h("td", {}, d.last_seen ? when(d.last_seen) : "Not yet"), h("td", {}, d.last_ip || ""),
      h("td", { class: "num" }, !d.this && h("button", { type: "button", class: "link danger-text", onclick: async (e) => { const b = e.currentTarget; if (await confirmBox(`Remove ${d.label}?`, "Anyone signed in on it is signed out at once, and it cannot open EduCRM again until a manager approves it.", "Remove", { danger: true })) { await act(b, () => post(`/api/security/devices/${d.id}`, { approve: false }), "Computer removed."); load(); } } }, "Remove"))))))),
      h("p", { class: "soft" }, "To add a computer, open EduCRM on it. It shows a code and appears here for you to approve."));
  }
  function drawNetwork() {
    const cidr = h("input", { type: "text", placeholder: "192.168.1.0/24", required: true }), label = h("input", { type: "text", placeholder: "Second floor", maxlength: 40 });
    fill(body, h("p", {}, "EduCRM answers only these networks. Anyone else sees a closed page, whatever their password."), h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Network"), h("th", {}, "Name"), h("th", {}, ""))), h("tbody", {}, data.networks.map((n) => h("tr", {}, h("td", {}, h("b", {}, n.cidr)), h("td", {}, n.label), h("td", { class: "num" }, h("button", { type: "button", class: "link danger-text", onclick: (e) => act(e.currentTarget, () => ask("DELETE", `/api/security/networks/${n.id}`), "Network removed.").then(load) }, "Remove"))))))),
      h("form", { class: "row wrap end-align", onsubmit: async (e) => { e.preventDefault(); if (await act($("button.primary", body), () => post("/api/security/networks", { cidr: cidr.value, label: label.value }), "Network added.")) load(); } }, field("Network", cidr), field("Name", label), h("button", { class: "primary" }, "Add network")));
  }

  function drawLog() {
    let kind = "", staff = "", entries = [], total = 0;
    const list = h("tbody", {}), more = h("div", {}), check = h("div", { "aria-live": "polite" });
    const fetchLog = async (before) => {
      try { const out = await post("/api/security/log", { kind: kind || undefined, staff: Number(staff) || undefined, before }); entries = before ? [...entries, ...out.entries] : out.entries; total = out.total; draw(out.entries.length === 40); } catch (error) { oops(error); }
    };
    const draw = (again) => {
      let last = "";
      fill(list, folded(entries).map((e) => { const d = dayName(e.at), first = d !== last; last = d; return [first && h("tr", { class: "day" }, h("td", { colspan: 5 }, d)), h("tr", { class: ["refused", "message.blocked", "access.paused", "signin.failed"].includes(e.action) ? "bad" : "" }, h("td", {}, clock(e.at)), h("td", {}, h("b", {}, e.who), " ", e.many ? `opened ${e.many} test records` : plain(e)), h("td", {}, e.device || ""), h("td", {}, e.ip || ""), h("td", { class: "num soft", title: "Each entry is sealed with a mark that depends on every entry before it." }, `${e.seq}. ${e.mark}`))]; }));
      fill(more, again && h("button", { type: "button", onclick: () => fetchLog(entries.at(-1).seq) }, "Show older"));
    };
    const people = app.staff || [];
    fill(body, h("div", { class: "row wrap" }, select([["", "Everything"], ["views", "Records opened"], ["refusals", "Refused and blocked"], ["messages", "Messages and calls"], ["changes", "Security changes"]], "", { "aria-label": "Show", onchange: (e) => { kind = e.target.value; fetchLog(); } }),
      select([["", "Everyone"], ...people.map((p) => [p.id, p.name])], "", { "aria-label": "Person", onchange: (e) => { staff = e.target.value; fetchLog(); } }), h("span", { class: "grow" }),
      h("button", { type: "button", onclick: async (e) => { const r = await act(e.currentTarget, () => post("/api/security/verify")); if (r) fill(check, h("p", { class: `verdict ${r.ok ? "good" : "bad"}` }, icon(r.ok ? "check" : "alert"), r.ok ? `All ${r.checked.toLocaleString("en-IN")} entries checked. None was changed or removed.` : `${r.why}.`)); } }, icon("security", 18), "Check for tampering")), check,
      h("div", { class: "table-wrap" }, h("table", { class: "log" }, h("thead", {}, h("tr", {}, ["Time", "What happened", "Computer", "Address", "Seal"].map((x, i) => h("th", { class: i === 4 ? "num" : "" }, x)))), list)), more);
    fetchLog();
  }

  function drawTest() {
    const out = h("div", { "aria-live": "polite" }), button = h("button", { type: "button", class: "primary large", onclick: run }, icon("security"), "Run the break-in test");
    async function run() {
      fill(out, h("p", { class: "soft" }, "Attacking this server..."));
      const r = await act(button, () => post("/api/security/break-in"));
      if (!r) { fill(out); return; }
      const list = h("ol", { class: "attacks" }), held = r.results.filter((x) => x.held).length, verdict = h("p", { class: "verdict" });
      fill(out, verdict, list);
      const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
      for (const x of r.results) {
        list.append(h("li", { class: x.held ? "held" : "broken" }, icon(x.held ? "check" : "cross", 20), h("div", {}, h("b", {}, x.title), h("span", {}, x.how)), h("div", { class: "answer" }, h("b", {}, x.held ? "Stopped" : "Got through"), h("span", {}, x.answer))));
        if (!calm) await new Promise((ok) => setTimeout(ok, 90));
      }
      verdict.classList.add(held === r.results.length ? "good" : "bad");
      fill(verdict, icon(held === r.results.length ? "check" : "alert"), `${held} of ${r.results.length} attacks stopped.`);
      load(false);
    }
    fill(body, h("p", { class: "lead" }, "Twenty attacks on this running copy of EduCRM: from home, through a web tunnel, on an unregistered laptop, with a stolen sign-in, against the raw database file and more. Beside each one is what EduCRM answered."), button, out);
  }

  function drawLost() {
    const what = select([["", "Choose"], ...data.devices.filter((d) => d.status === "registered").map((d) => [`device:${d.id}`, d.label]), ...(app.staff || []).map((p) => [`staff:${p.id}`, `Account of ${p.name}`])], ""), local = (ms) => new Date(ms - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 16);
    const from = h("input", { type: "datetime-local", value: local(now() - 7 * 864e5) }), to = h("input", { type: "datetime-local", value: local(now()) }), out = h("div", { "aria-live": "polite" });
    fill(body, h("p", { class: "lead" }, "If a computer is stolen or an account misused, the log shows exactly whose records were open. The DPDP Rules give 72 hours to report the details to the Data Protection Board."), h("form", { class: "row wrap end-align", onsubmit: async (e) => {
      e.preventDefault();
      const [type, id] = what.value.split(":");
      if (!id) { toast("Choose a computer or an account.", { bad: true }); return; }
      const r = await act($("button.primary", body), () => post("/api/security/exposure", { [type]: type === "staff" ? Number(id) : id, from: new Date(from.value).getTime(), to: new Date(to.value).getTime() }));
      if (!r) return;
      fill(out, h("div", { class: "figures" }, [["Records opened in full", r.opened], ["Names seen in lists only", r.listed], ["Of these, under 18", r.minors]].map(([a, b]) => h("div", { class: "figure" }, h("span", {}, a), h("strong", {}, b)))),
        h("div", { class: "report" }, h("h3", {}, "Draft report for the Data Protection Board"), h("p", {}, `Between ${whenIn(r.from)} and ${whenIn(r.to)}, "${r.what}" was used to open ${count(r.opened, "student record")} in full (name, city, programme and conversation)${r.listed ? ` and to list ${count(r.listed, "more name")} with their programme` : ""}. No phone number or email address was exposed: EduCRM never sends them to a screen. ${r.minors ? `${count(r.minors, "of these students is", "of these students are")} under 18. ` : ""}${r.gone ? "It can no longer open EduCRM." : ""}`), !r.gone && h("p", { class: "row" }, h("b", { class: "red" }, type === "device" ? "This computer can still open EduCRM." : "This account can still sign in."), h("button", { type: "button", class: "danger", onclick: async (ev) => { await act(ev.currentTarget, () => type === "device" ? post(`/api/security/devices/${id}`, { approve: false }) : post(`/api/people/${id}`, { active: false }), "Shut out."); e.target.requestSubmit(); } }, "Shut it out now")), h("p", {}, h("b", {}, `Send the full report by ${whenIn(r.report_by)}.`), " Tell each affected student without delay: what happened, what it could mean, what you have done, what they can do, and who to contact.")));
    } }, field("What was lost?", what), field("From", from), field("To", to), h("button", { class: "primary" }, "Show who was affected")), out);
  }

  async function load(redraw = true) {
    try { data = await get("/api/security", { quiet: Boolean(data) }); drawStrip(); if (redraw && current !== "log" && current !== "test" && current !== "lost") TABS[current](); } catch (error) { oops(error); }
  }
  const off = on("security", () => load());
  get("/api/floor").then((f) => { app.staff = f.people; }).catch(() => {}).then(() => load(false)).then(() => { if (data) TABS[current](); });
  return { root, change: (next) => { current = TABS[next] ? next : "now"; if (data) { drawStrip(); TABS[current](); } }, leave: off };
}
