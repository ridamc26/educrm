// This computer's key. The browser creates it, keeps it and signs with it, but
// cannot export it: `extractable` is false, so not even this code can read it.
const text = new TextEncoder();
const hex = (buffer) => [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, "0")).join("");
const b64 = (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer)));
const sha256 = (data) => crypto.subtle.digest("SHA-256", data);

function store(mode, work) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("educrm", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("device");
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const tx = open.result.transaction("device", mode);
      const request = work(tx.objectStore("device"));
      tx.oncomplete = () => { open.result.close(); resolve(request.result); };
      tx.onerror = () => { open.result.close(); reject(tx.error); };
    };
  });
}

let device = null;
export async function thisDevice() {
  if (device) return device;
  device = await store("readonly", (s) => s.get("key"));
  if (!device) {
    const pair = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, false, ["sign", "verify"]);
    const raw = await crypto.subtle.exportKey("spki", pair.publicKey);
    device = { key: pair.privateKey, publicKey: b64(raw), id: hex(await sha256(raw)).slice(0, 20) };
    await store("readwrite", (s) => s.put(device, "key"));
  }
  return device;
}

// Sign one request: method, address, time, a number used once, the session and the body.
export async function prove(method, target, body, token, time) {
  const { key, id } = await thisDevice();
  const stamp = String(time), nonce = hex(crypto.getRandomValues(new Uint8Array(10)));
  const parts = [method, target, stamp, nonce, hex(await sha256(text.encode(token))), hex(await sha256(text.encode(body)))];
  const signature = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, text.encode(parts.join("\n")));
  return `${id}.${stamp}.${nonce}.${b64(signature).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "")}`;
}
