// Real phones that joined this demo by its code. A phone can ask for what a student can, on the public
// door, and can knock on the office door from outside. It cannot reach the office screens.
import { Room, toText } from "./relay.js";

const MOST = 25, STUDENT = /^\/(open|phone)\/[\w+/-]+$/, LONGEST = 9000, BUSY = 60, ALL_BUSY = 240; // requests in ten seconds, from one phone and from all of them
const lately = (times) => times.filter((at) => Date.now() - at < 10000);

export class Phones {
  constructor(ask, changed) { Object.assign(this, { ask, changed, phones: new Map(), times: [], room: null, address: "" }); }

  async open() {
    const secret = crypto.getRandomValues(new Uint8Array(15));
    this.room = await Room.open(secret, undefined, (note) => this.#hear(note), () => this.changed());
    this.room.follow("desk");
    this.address = new URL(`join/#${this.room.relay}${toText(secret)}`, location.href).href;
    this.timer = setInterval(() => this.#tidy(), 5000);
  }
  stop() { // the person at the desk has had enough: every phone goes, and the code stops working
    clearInterval(this.timer);
    for (const [from, phone] of this.phones) this.#forget(from, phone);
    this.room.close();
  }
  get count() { return this.phones.size; }

  #hear(note) {
    const { from, t } = note;
    if (typeof from !== "string" || !/^[\w-]{8}$/.test(from)) return;
    let phone = this.phones.get(from);
    if (!phone) {
      if (t === "bye") return;
      if (this.phones.size >= MOST) { // room for a new one: the phone that has been quiet longest steps out, and is back as soon as it speaks
        const [quiet, old] = [...this.phones].reduce((a, b) => (b[1].asked < a[1].asked ? b : a));
        if (Date.now() - old.asked < 10000) return;
        this.#forget(quiet, old);
      }
      this.phones.set(from, (phone = { number: this.phones.size + 1, open: new Map(), told: new Map(), times: [], asked: 0 }));
      this.changed();
    }
    phone.seen = Date.now();
    if (t === "hi" || t === "here") this.room.send(from, { t });
    else if (t === "ask") this.#answer(from, phone, note);
    else if (t === "stop") { phone.open.get(note.id)?.(); phone.open.delete(note.id); }
    else if (t === "bye") this.#forget(from, phone);
  }
  #answer(from, phone, { id, door, method, target, body }) {
    if (!Number.isInteger(id) || phone.open.has(id)) return;
    if (phone.told.has(id)) { this.room.send(from, phone.told.get(id)); return; } // our reply was lost, so say it again
    const knock = door === "home" && method === "GET" && target === "/", student = door === "public" && STUDENT.test(target) && (method === "POST" || target.endsWith("/live"));
    phone.times = lately(phone.times);
    this.times = lately(this.times);
    phone.asked = Date.now();
    if ((!knock && !student) || (body || "").length > LONGEST || phone.times.push(Date.now()) > BUSY || this.times.push(Date.now()) > ALL_BUSY) { this.room.send(from, { t: "whole", id, status: 403, b: "" }); return; }
    const live = target.endsWith("/live"), pieces = [];
    let status = 0;
    phone.open.set(id, this.ask(`phone-${from}`, { method, target, headers: { "content-type": "application/json", "x-visitor": `phone-${phone.number}` }, body }, {
      start: (code) => { status = code; if (live) this.room.send(from, { t: "start", id, status }); },
      piece: (bytes) => { if (live) this.room.send(from, { t: "piece", id, b: toText(bytes) }); else pieces.push(...bytes); },
      done: () => {
        phone.open.delete(id);
        if (live) { this.room.send(from, { t: "done", id }); return; }
        const whole = { t: "whole", id, status, b: toText(pieces) };
        phone.told.set(id, whole);
        if (phone.told.size > 30) phone.told.delete(phone.told.keys().next().value);
        this.room.send(from, whole);
      },
      failed: () => { phone.open.delete(id); this.room.send(from, { t: "whole", id, status: 500, b: "" }); },
    }, knock ? "home" : "public"));
  }
  #forget(from, phone) { phone.open.forEach((stop) => stop()); this.phones.delete(from); this.changed(); }
  #tidy() { for (const [from, phone] of this.phones) if (Date.now() - phone.seen > 50000) this.#forget(from, phone); }
}
