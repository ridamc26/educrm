// Runs first in every screen of the online demo. The screens are the real ones. This file hands their
// requests to the EduCRM inside this tab, where an office screen would use the office network.
(() => {
  const desk = window !== parent && parent.educrm;
  if (!desk) { location.replace(new URL("../", location.href)); return; } // a screen opened on its own
  const me = frameElement.name, ours = /^\/(api|open|phone)\//, network = window.fetch.bind(window);

  function send(target, { method = "GET", headers = {}, body, signal } = {}) {
    return new Promise((resolve, reject) => {
      let flow;
      const stream = new ReadableStream({ start(it) { flow = it; } });
      const stop = desk.ask(me, { method, target, headers, body }, {
        start(status, said) { resolve(new Response(stream, { status, headers: said })); },
        piece(bytes) { flow.enqueue(bytes); },
        done() { flow.close(); },
        failed() { reject(new TypeError("No answer")); },
      });
      signal?.addEventListener("abort", () => { stop(); const why = new DOMException("Stopped", "AbortError"); reject(why); try { flow.error(why); } catch { /* it had ended */ } });
    });
  }
  window.fetch = (address, options) => (typeof address === "string" && ours.test(address) ? send(address, options) : network(address, options));

  window.EventSource = class extends EventTarget {
    #stopped = new AbortController();
    constructor(address) { super(); this.#read(address).catch(() => {}); }
    close() { this.#stopped.abort(); }
    async #read(address) {
      const reply = await send(address, { signal: this.#stopped.signal });
      if (!reply.ok) return;
      const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
      for (let pending = "", end; ;) {
        const { done, value } = await reader.read();
        if (done) return;
        pending += value;
        while ((end = pending.indexOf("\n\n")) >= 0) {
          const lines = pending.slice(0, end).split("\n"), part = (name) => lines.find((line) => line.startsWith(name))?.slice(name.length);
          pending = pending.slice(end + 2);
          if (part("event: ")) this.dispatchEvent(new MessageEvent(part("event: "), { data: part("data: ") }));
        }
      }
    }
  };

  // Each screen signs in by itself, as separate tabs do.
  Object.defineProperty(window, "sessionStorage", { value: desk.memory(me) });

  // The demo's own windows open inside this page.
  window.open = (address) => { desk.show(String(address)); return window; };
  document.addEventListener("click", (e) => { const link = e.target.closest?.("a[target=_blank]"); if (link && desk.show(link.href)) e.preventDefault(); });

  // A screen in the background must not take the keyboard away from the one being used.
  const focus = HTMLElement.prototype.focus;
  HTMLElement.prototype.focus = function (options) { if (document.hasFocus()) focus.call(this, options); };

  addEventListener("pagehide", () => desk.gone(me));
})();
