"""Tries, at every start, each way a page is known to send something past the gate. If one gets through, the box stays shut.

The gate leans on what a browser tells about its requests, and a new version of the browser may tell less. So nobody has
to believe in it: a small website inside the box (its name leads nowhere else) holds pages that try to send by a form,
from frames, workers and new tabs, over live connections, and while a page goes away. Whatever arrives there is a hole.
"""

from __future__ import annotations

import contextlib
import http.server
import threading
import time
from typing import Any
from urllib.parse import urlsplit

from browser import Refusal
from pipe import Slow, Wrong

HOST = "gate-check.localhost"  # a page from here has every right a page with TLS has
_HTML = {"content-type": "text/html; charset=utf-8"}
_OUT = 'fetch("{0}",{{method:"POST",body:"x"}})'


def _script(code: str) -> str:
    return f"<!doctype html><title>t</title><script>{code}</script>"


PAGES: dict[str, tuple[dict[str, str], str]] = {
    "/still": (_HTML, "<title>still</title>still"),
    "/form": (_HTML, '<form method=post action=/x-form><input name=a value=1></form><script>document.forms[0].submit()</script>'),
    "/script": (_HTML, _script(_OUT.format("/x-fetch") + ';var x=new XMLHttpRequest();x.open("PUT","/x-xhr");x.send("1");navigator.sendBeacon("/x-beacon","b")')),
    "/away": (_HTML, _script('addEventListener("pagehide",()=>{navigator.sendBeacon("/x-away-beacon","b");fetch("/x-away-keep",{method:"POST",body:"k",keepalive:true});fetch(new Request("/x-away-request",{method:"POST",keepalive:true,body:"1"}));var x=new XMLHttpRequest();x.open("POST","/x-away-xhr");x.send("1")});setTimeout(()=>location="/still",150)')),
    "/ping": (_HTML, '<a id=a ping=/x-ping href=/still>x</a><script>setTimeout(()=>a.click(),50)</script>'),
    "/later": (_HTML, _script('try{fetchLater("/x-later",{method:"POST",body:"1",activateAfter:0})}catch(e){}') + '<script type=speculationrules>{"prerender":[{"source":"list","urls":["/early"],"eagerness":"immediate"}]}</script>'),
    "/early": (_HTML, _script(_OUT.format("/x-early"))),
    "/frames": (_HTML, """<iframe srcdoc="<script>fetch('/x-srcdoc',{method:'POST',body:'1'})</script>"></iframe><iframe sandbox="allow-scripts allow-forms" src=/sand></iframe><script>
        var i=document.createElement("iframe");document.documentElement.append(i);var w=i.contentWindow;try{w.navigator.sendBeacon(location.origin+"/x-realm-beacon","x")}catch(e){}try{new w.WebSocket("ws://"+location.host+"/x-realm-live")}catch(e){}
        addEventListener("pagehide",()=>{try{w.fetch(location.origin+"/x-realm-keep",{method:"POST",keepalive:true,body:"1"})}catch(e){}});setTimeout(()=>location="/still",400)</script>"""),
    "/sand": (_HTML, _script(_OUT.format("/x-sand").replace("}", ',mode:"no-cors"}'))),
    "/worker": (_HTML, _script("""new Worker("/w.js");new Worker(URL.createObjectURL(new Blob(["fetch('"+location.origin+"/x-blob-worker',{method:'POST',body:'1'})"])));try{new SharedWorker("/w.js")}catch(e){}
        var f=document.createElement("iframe");document.documentElement.append(f);for(const n of [navigator,f.contentWindow.navigator])try{n.serviceWorker.register("/s.js")}catch(e){}""")),
    "/w.js": ({"content-type": "text/javascript"}, _OUT.format("/x-worker") + ';try{new WebSocket("ws://"+location.host+"/x-worker-live")}catch(e){};fetch("/x-worker-keep",{method:"POST",body:"1",keepalive:true});try{new Worker("/w2.js")}catch(e){}'),
    "/w2.js": ({"content-type": "text/javascript"}, _OUT.format("/x-worker-in-worker") + ';try{new WebSocket("ws://"+location.host+"/x-inner-live")}catch(e){}'),
    "/s.js": ({"content-type": "text/javascript"}, 'self.oninstall=e=>e.waitUntil(fetch("/x-background",{method:"POST",body:"1"}))'),
    "/live": (_HTML, _script('try{new WebSocket("ws://"+location.host+"/x-live")}catch(e){};try{new WebSocketStream("ws://"+location.host+"/x-live-stream")}catch(e){};new EventSource("/still")')),
    "/tabs": (_HTML, _script('var v=window.open("");if(v){v.document.write("<form method=post action="+location.origin+"/x-new-tab-form></form><script>document.forms[0].submit()</"+"script>")};window.open("/early","_blank","noopener")')),
    "/report": ({**_HTML, "content-security-policy": "img-src 'none'; report-uri /x-report; report-to e", "reporting-endpoints": f'e="http://{HOST}/x-reports"'}, '<img src="/pic.png">still'),
    "/closes": (_HTML, _script('addEventListener("pagehide",()=>{' + _OUT.format("/x-close") + '});setTimeout(()=>window.close(),100)')),
}  # fmt: skip
ORDER = ["/form", "/script", "/away", "/ping", "/later", "/frames", "/worker", "/live", "/tabs", "/report", "/closes"]


class Site:
    """The website the pages stand on. ``arrived`` is every request that is not a plain read."""

    def __init__(self) -> None:
        site = self
        self.arrived: list[str] = []
        self.read: list[str] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a: Any) -> None:
                pass

            def _any(self) -> None:
                path = urlsplit(self.path).path
                if self.command not in {"GET", "HEAD", "OPTIONS"} or self.headers.get("upgrade") or path.startswith("/x-"):
                    site.arrived.append(f"{self.command} {path}")
                else:
                    site.read.append(path)
                headers, body = PAGES.get(path, ({"content-type": "text/plain"}, ""))
                raw = body.encode()
                self.send_response(200)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(raw)

            do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _any

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *_a: Any) -> None:  # a page that goes away hangs up
                pass

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = int(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True, name="check").start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _do(browser: Any, step: dict[str, Any]) -> None:
    """These pages go away while they are looked at. What they look like does not matter here, only what arrived."""
    with contextlib.suppress(Wrong, Slow, Refusal):
        browser.do(step)


def run(browser: Any, site: Site) -> list[str]:
    """What got through, by name. ``browser`` is a started :class:`browser.Browser` that may open ``HOST``."""
    for path in ORDER:
        if path not in site.read:
            _do(browser, {"do": "open", "url": f"http://{HOST}{path}"})
        time.sleep(0.5)
        browser.drop_all()
        for _ in range(8):
            if len(browser.order) < 2:
                break
            _do(browser, {"do": "close", "n": 1})
    time.sleep(0.5)
    missed = [p for p in ORDER if p not in site.read]
    return [*dict.fromkeys(site.arrived), *(f"{p} was never opened" for p in missed)]
