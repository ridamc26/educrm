// Requests from students' browsers. Nothing here can read a student record.
export async function open(path, data = {}) {
  let reply;
  try { reply = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }); } catch { throw new Error("No connection. Check your internet and try again."); }
  const out = await reply.json().catch(() => ({}));
  if (!reply.ok) throw Object.assign(new Error(out.error?.message || "Something went wrong. Please try again."), out.error);
  return out;
}
export const token = () => location.pathname.split("/").pop();
