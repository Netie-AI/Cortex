/* Runs first in every page, frame and worker. Whatever a page asks for or sends as a request is held by the gate, whether
   it knows or not. Live connections are the one thing the browser does not show to the gate, so they are shut here, and
   the door shuts them once more. gate_check.py tries every way at every start. */
(() => {
  const g = globalThis;
  const drop = (o, k) => { try { if (k in o) delete o[k]; } catch { /* it stays; the check at the start would find it */ } };

  /* It fails at once, the way it does behind a strict office network. Pages know that and go on without it. */
  class WebSocket extends EventTarget {
    constructor(url) {
      super(); this.url = String(url); this.readyState = 3; this.protocol = this.extensions = ""; this.bufferedAmount = 0; this.binaryType = "blob"; this.onopen = this.onmessage = this.onerror = this.onclose = null;
      setTimeout(() => { for (const n of ["error", "close"]) { const e = new Event(n); if (n === "close") Object.assign(e, { code: 1006, reason: "", wasClean: false }); this.dispatchEvent(e); const f = this["on" + n]; if (typeof f === "function") f.call(this, e); } }, 0);
    }
    send() { throw new DOMException("The connection is closed.", "InvalidStateError"); }
    close() {}
  }
  Object.assign(WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
  try { Object.defineProperty(g, "WebSocket", { value: WebSocket, writable: true, configurable: true, enumerable: false }); } catch { drop(g, "WebSocket"); }
  for (const n of ["WebSocketStream", "WebTransport", "RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel", "BackgroundFetchManager"]) drop(g, n);
  const N = (g.Navigator || g.WorkerNavigator)?.prototype;
  if (N) drop(N, "serviceWorker");
  if (g.document) try { Object.defineProperty(g, "print", { value() {}, writable: true, configurable: true }); } catch { /* there is no printer */ }
})()
