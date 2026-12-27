// Two browsers pass sealed notes through a public message relay (MQTT over a web socket).
// The key is only in the code on the screen, so the relay cannot read or change what passes.
// Nothing here connects to anything until somebody asks for that code.
const RELAYS = [["wss://broker.emqx.io:8084/mqtt"], ["wss://broker.hivemq.com:8884/mqtt"], ["wss://public.cloud.shiftr.io:443/", "public"]];
const bytesOf = new TextEncoder(), textOf = new TextDecoder();
export function toText(bytes) {
  let raw = "";
  for (let i = 0; i < bytes.length; i += 4096) raw += String.fromCharCode(...bytes.slice(i, i + 4096));
  return btoa(raw).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}
export const toBytes = (text) => Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));

// ---- the few MQTT packets we need ---------------------------------------------------
const word = (text) => { const b = bytesOf.encode(text); return new Uint8Array([b.length >> 8, b.length & 255, ...b]); };
function packet(kind, ...parts) {
  const size = parts.reduce((n, p) => n + p.length, 0), head = [kind];
  let left = size;
  do { head.push((left & 127) | (left > 127 ? 128 : 0)); left >>= 7; } while (left); // the length, seven bits at a time
  const out = new Uint8Array(head.length + size);
  out.set(head);
  let at = head.length;
  for (const p of parts) { out.set(p, at); at += p.length; }
  return out;
}
function* packets(held) { // whole packets from the front of `held.bytes`; what is left stays there
  for (;;) {
    const b = held.bytes;
    let size = 0, at = 1, more = true;
    for (let shift = 0; more; shift += 7, at += 1) {
      if (at >= b.length) return;
      size |= (b[at] & 127) << shift;
      more = b[at] > 127;
    }
    if (b.length < at + size) return;
    held.bytes = b.slice(at + size);
    yield [b[0] >> 4, b.subarray(at, at + size)];
  }
}

function connect([address, login], heard, gone) {
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(address, "mqtt"), held = { bytes: new Uint8Array() };
    let beat, open = false;
    const line = {
      follow: (topic) => socket.send(packet(0x82, new Uint8Array([0, 1]), word(topic), new Uint8Array([0]))),
      send: (topic, body) => socket.send(packet(0x30, word(topic), body)),
      close() { clearInterval(beat); socket.onclose = null; socket.close(); },
    };
    const late = setTimeout(() => socket.close(), 9000);
    socket.binaryType = "arraybuffer";
    socket.onopen = () => {
      const who = [word(`educrm-${toText(crypto.getRandomValues(new Uint8Array(9)))}`), ...(login ? [word(login), word(login)] : [])];
      socket.send(packet(0x10, word("MQTT"), new Uint8Array([4, login ? 0xc2 : 2, 0, 45]), ...who));
      beat = setInterval(() => socket.send(new Uint8Array([0xc0, 0])), 25000);
    };
    socket.onmessage = ({ data }) => {
      const next = new Uint8Array(data), all = new Uint8Array(held.bytes.length + next.length);
      all.set(held.bytes);
      all.set(next, held.bytes.length);
      held.bytes = all;
      for (const [kind, body] of packets(held)) {
        if (kind === 2) { if (body[1]) socket.close(); else { open = true; clearTimeout(late); resolve(line); } }
        if (kind === 3) { const n = (body[0] << 8) | body[1]; heard(textOf.decode(body.subarray(2, 2 + n)), body.slice(2 + n)); }
      }
    };
    socket.onclose = () => { clearInterval(beat); clearTimeout(late); if (open) gone(); else reject(new Error("The relay did not answer")); };
  });
}

// ---- a room that only the holders of its key can use ------------------------------------
export class Room {
  /** `relay` is the number in the code, or undefined to use whichever relay answers first. */
  static async open(secret, relay, heard, state = () => {}) {
    const room = new Room();
    const from = async (use) => new Uint8Array(await crypto.subtle.digest("SHA-256", new Uint8Array([...bytesOf.encode(use), ...secret])));
    const name = await from("room");
    room.key = await crypto.subtle.importKey("raw", await from("key"), "AES-GCM", false, ["encrypt", "decrypt"]);
    Object.assign(room, { base: `educrm-demo/${toText(name.slice(0, 12))}/`, heard, state, mine: [], out: Promise.resolve(), in: Promise.resolve(), line: null, shut: false, sent: 0, seen: {} });
    const tries = relay === undefined ? RELAYS.map((_, i) => i) : [relay];
    room.relay = await Promise.any(tries.map(async (i) => {
      const line = await room.#dial(i);
      if (room.line || room.shut) line.close(); else room.line = line;
      return i;
    }));
    state(true);
    return room;
  }
  #dial(i) {
    let line;
    return connect(RELAYS[i], (topic, body) => this.#take(topic, body), () => { if (this.line === line) this.#again(i); }).then((it) => (line = it));
  }
  async #again(i) { // the connection dropped: keep trying until the room is closed
    this.line = null;
    this.state(false);
    for (let wait = 700; !this.shut && !this.line; wait = Math.min(wait * 2, 8000)) {
      await new Promise((r) => setTimeout(r, wait));
      try { const line = await this.#dial(i); if (this.shut) line.close(); else { this.line = line; this.mine.forEach((name) => line.follow(this.base + name)); this.state(true); } } catch { /* try again */ }
    }
  }
  follow(name) { this.mine.push(name); this.line?.follow(this.base + name); }
  /** Seal one note and send it to `name`. Notes leave in the order they were written. */
  send(name, note) {
    const plain = bytesOf.encode(JSON.stringify({ n: (this.sent += 1), ...note }));
    this.out = this.out.then(async () => {
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const sealed = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: bytesOf.encode(name) }, this.key, plain));
      const body = new Uint8Array(12 + sealed.length);
      body.set(iv);
      body.set(sealed, 12);
      this.line?.send(this.base + name, body);
    }).catch(() => {});
  }
  #take(topic, body) {
    const name = topic.slice(this.base.length);
    this.in = this.in.then(async () => {
      const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: body.subarray(0, 12), additionalData: bytesOf.encode(name) }, this.key, body.subarray(12));
      const note = JSON.parse(textOf.decode(plain)), from = note.from || "";
      if (note.n <= (this.seen[from] || 0)) return; // the relay repeated an old note
      this.seen[from] = note.n;
      this.heard(note);
    }).catch(() => {}); // not sealed with our key
  }
  async close() { this.shut = true; await this.out; this.line?.close(); this.line = null; }
}
