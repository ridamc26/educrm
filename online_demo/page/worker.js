// The office server, inside this tab: the browser's own Python runs EduCRM, with its database in memory.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const TOTAL = 1; // bytes to load, filled in by build.py
const DOORS = { office: 8470, public: 8471, home: 8472 };
let loaded = 0, demo = null;

// Count what arrives, to move the bar.
const plain = self.fetch.bind(self);
self.fetch = async (...asked) => {
  const reply = await plain(...asked);
  if (!reply.ok || !reply.body) return reply;
  const counted = reply.body.pipeThrough(new TransformStream({ transform(piece, out) { loaded += piece.length; postMessage({ loaded: Math.min(1, loaded / TOTAL) }); out.enqueue(piece); } }));
  return new Response(counted, { status: reply.status, headers: reply.headers });
};

async function start(student) {
  const near = (name) => new URL(name, import.meta.url).href;
  const program = fetch(near("educrm.zip")).then((reply) => reply.arrayBuffer());
  const python = await loadPyodide({ indexURL: near("pyodide/") });
  await python.loadPackage(["cryptography", "starlette", "anyio", "sniffio", "typing-extensions"], { messageCallback() {} });
  python.unpackArchive(new Uint8Array(await program), "zip", { extractDir: "/educrm" });
  postMessage({ stage: "Starting the server and inventing its students" });
  python.runPython("import sys; sys.path.insert(0, '/educrm')");
  demo = python.pyimport("online_demo.in_browser");
  const setup = demo.start(student);
  demo.keep_time();
  postMessage({ ready: setup });
}

async function ask({ id, door, method, target, headers, body }) {
  const bytes = (view) => { const copy = view.toJs(); view.destroy(); return copy; };
  try {
    await demo.ask(id, DOORS[door], method, target, JSON.stringify(headers), body || "",
      (status, said) => postMessage({ id, status, headers: JSON.parse(said) }),
      (piece) => { const copy = bytes(piece); postMessage({ id, piece: copy }, [copy.buffer]); });
  } catch (error) {
    console.error(error);
    postMessage({ id, failed: true });
    return;
  }
  postMessage({ id, done: true });
}

onmessage = ({ data }) => {
  if (data.start) start(data.start).catch((error) => { console.error(error); postMessage({ failed: String(error.message || error).slice(-300) }); });
  else if (data.stop) demo?.stop(data.stop);
  else ask(data);
};
