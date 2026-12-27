// Every request to the server goes through here, signed by this computer.
import { now, setClock } from "/dom.js";
import { prove, thisDevice } from "./device.js";

export class Refusal extends Error {
  constructor(error, status) { super(error.message); Object.assign(this, error, { status }); }
}

// The session lives in this tab only. Closing the tab signs you out.
let token = sessionStorage.getItem("session") || "";
export const signedIn = () => Boolean(token);
export function setToken(value) {
  token = value || "";
  if (token) sessionStorage.setItem("session", token); else sessionStorage.removeItem("session");
}

const watchers = new Map(); // code -> what the app does about it
export const onRefusal = (codes, act) => codes.forEach((c) => watchers.set(c, act));

export async function ask(method, path, data, { quiet = false, again = false } = {}) {
  const body = data === undefined ? "" : JSON.stringify(data);
  let reply;
  try {
    reply = await fetch(path, {
      method, body: body || undefined, cache: "no-store",
      headers: { "Content-Type": "application/json", "X-EduCRM-Proof": await prove(method, path, body, token, now()), ...(token && { Authorization: `Bearer ${token}` }), ...(quiet && { "X-EduCRM-Quiet": "1" }) },
    });
  } catch {
    throw new Refusal({ code: "OFFLINE_SERVER", message: "Cannot reach the office server. Check the network cable or Wi-Fi." }, 0);
  }
  const out = await reply.json().catch(() => ({}));
  if (!reply.ok) {
    const refusal = new Refusal(out.error || { code: "ERROR", message: "Something went wrong. Try again." }, reply.status);
    if (refusal.code === "CLOCK" && !again) { // this computer's clock was changed while the page was open
      await hello();
      return ask(method, path, data, { quiet, again: true });
    }
    watchers.get(refusal.code)?.(refusal);
    throw refusal;
  }
  return out;
}
export const get = (path, options) => ask("GET", path, undefined, options);
export const post = (path, data = {}, options) => ask("POST", path, data, options);

export async function hello() {
  const { publicKey } = await thisDevice();
  const reply = await fetch("/api/hello", { method: "POST", body: JSON.stringify({ public_key: publicKey }), cache: "no-store" });
  const out = await reply.json();
  if (!reply.ok) throw new Refusal(out.error, reply.status);
  setClock(out.now);
  return out;
}
export async function register(label, setup = "") {
  const { publicKey } = await thisDevice();
  const agent = navigator.userAgent, browser = /Edg\//.test(agent) ? "Edge" : /Chrome\//.test(agent) ? "Chrome" : /Firefox\//.test(agent) ? "Firefox" : /Safari\//.test(agent) ? "Safari" : "Browser";
  const system = /Windows/.test(agent) ? "Windows" : /Android/.test(agent) ? "Android" : /iPhone|iPad/.test(agent) ? "iOS" : /Mac OS/.test(agent) ? "Mac" : "Linux";
  const reply = await fetch("/api/device/register", { method: "POST", body: JSON.stringify({ public_key: publicKey, label, setup, browser: `${browser} on ${system}` }) });
  const out = await reply.json();
  if (!reply.ok) throw new Refusal(out.error, reply.status);
  return out;
}

// ---- live notices -----------------------------------------------------------
const handlers = new Map();
export function on(kind, act) {
  if (!handlers.has(kind)) handlers.set(kind, new Set());
  handlers.get(kind).add(act);
  return () => handlers.get(kind).delete(act);
}
const tell = (kind, data) => handlers.get(kind)?.forEach((act) => act(data));

let stop = null;
export function disconnect() { stop?.abort(); stop = null; }
export async function connect() {
  disconnect();
  const control = (stop = new AbortController());
  let wait = 1000;
  while (!control.signal.aborted) {
    try {
      const reply = await fetch("/api/live", { headers: { Authorization: `Bearer ${token}`, "X-EduCRM-Proof": await prove("GET", "/api/live", "", token, now()) }, signal: control.signal, cache: "no-store" });
      if (reply.ok) {
        tell("online", true);
        wait = 1000;
        const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
        let pending = "";
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          pending += value;
          let end;
          while ((end = pending.indexOf("\n\n")) >= 0) {
            const lines = pending.slice(0, end).split("\n");
            pending = pending.slice(end + 2);
            const kind = lines.find((l) => l.startsWith("event: "))?.slice(7), data = lines.find((l) => l.startsWith("data: "))?.slice(6);
            if (kind) tell(kind, data ? JSON.parse(data) : {});
          }
        }
      } else if (reply.status === 401 || reply.status === 403) {
        const { error } = await reply.json().catch(() => ({}));
        if (error?.code !== "CLOCK") return;
        await hello();
      }
    } catch { /* the network dropped; try again below */ }
    if (control.signal.aborted) return;
    tell("online", false);
    await new Promise((r) => setTimeout(r, wait));
    wait = Math.min(wait * 2, 15000);
  }
}
