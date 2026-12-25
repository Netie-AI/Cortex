"""A stand-in for Pointer's hands host: the same JSON lines on stdin and stdout, a pretend desk instead of Windows.

    python -I tests/laptop_hands_fake.py ACTS_FILE [seconds for each step]

Every step that got as far as the "computer" is written to ACTS_FILE, so that a test can prove that one did not. It is as
strict as the real one where the link depends on it: unknown fields, the look, the window, names, a stop between two steps.
"""

import json
import re
import sys
import threading
import time

WINDOWS = {
    "w1": ["notes.txt - Notepad", "notepad"], "w2": ["Stock count.xlsx - Excel", "excel"], "w3": ["Family photos - Chat", "chatapp"],
    "w4": ["Wholesale oil prices - Google Chrome", "chrome"], "w5": ["Helpers - Netie Crew - Google Chrome", "chrome"], "w6": ["New tab - Google Chrome", "chrome"],
}  # fmt: skip
CONTROLS = {
    "w1": [["r1", "document", "Text editor", "old text"], ["r2", "button", "Save", None], ["r3", "button", "Open other", None]],
    "w2": [["r11", "cell", "B2", "14"], ["r12", "cell", "B3", ""], ["r13", "button", "Save", None], ["r14", "edit", "Name Box", "B2"]],
    "w3": [["r21", "text", "Private words", None]],
    "w4": [["r31", "edit", "Address and search bar", "prices.example/oil"], ["r32", "button", "Search", None]],
    "w5": [["r41", "button", "Allow this step", None]],
    "w6": [["r51", "edit", "Address and search bar", "127.0.0.1:9999/app#/laptop"], ["r52", "button", "Yes", None]],
}
TAG = f"k{int(time.time() * 1000) % 100000}"
FIELDS = {"hello": {"refuse"}, "windows": set(), "see": {"window", "find", "since", "budget", "picture"}, "do": {"look", "in", "steps"}, "stop": set()}


def q(text):
    return json.dumps(text, ensure_ascii=False)


class Host:
    def __init__(self, acts, pace):
        self.acts, self.pace, self.epoch, self.looks, self.lock = acts, pace, 0, 0, threading.Lock()

    def say(self, ident, **body):
        with self.lock:
            print(json.dumps({"id": ident, "ok": True, **body}), flush=True)

    def act(self, what):
        with open(self.acts, "a", encoding="utf-8") as out:
            out.write(what + "\n")

    def look(self, ref):
        self.looks += 1
        title, proc = WINDOWS[ref]
        ident = f"{TAG}.{self.looks}"
        rows = [f"{r} {role} {q(name)}" + (f" ={q(value)}" if value else "") for r, role, name, value in CONTROLS[ref]]
        return {"look": ident, "window": ref, "text": "\n".join([f"look {ident} {ref} {q(title)} {proc}", *rows]), "more": 0}

    def handle(self, m, epoch):
        ident, cmd = m["id"], m["cmd"]
        if set(m) - {"id", "cmd"} - FIELDS[cmd]:
            return self.say(ident, ok=False, error="unknown field")
        if cmd == "hello":
            return self.say(ident, host="netie-hands", version=1, session=TAG)
        if cmd == "windows":
            lines = [f"{r} {q(t)} {p}{' [front]' if r == 'w1' else ''}" for r, (t, p) in WINDOWS.items()]
            return self.say(ident, text="\n".join([*lines, "(2 more closed to helpers: security, bank, password, command or approval windows)"]))
        if cmd == "see":
            if m.get("window") not in WINDOWS:
                return self.say(ident, ok=False, error='more than one window matches: w3 "Family photos - Chat" chatapp')
            self.act(f"look {m['window']}")
            return self.say(ident, **self.look(m["window"]))
        return self.do(ident, m, epoch)

    def do(self, ident, m, epoch):
        log, done, stopped, last = [], 0, "", None
        starts = all("app" in s for s in m["steps"])
        if not starts:
            at = m["in"]
            if not re.fullmatch(rf"{TAG}\.[0-9]+", m["look"]):
                return self.say(ident, ok=False, error="that look is from before a restart; look again")
            if WINDOWS.get(at["window"]) != [at["title"], at["proc"]]:
                return self.say(ident, ok=False, error=f"{at['window']} is not the window that was approved; look again")
            last = at["window"]
        for step in m["steps"]:
            end = time.monotonic() + self.pace
            while time.monotonic() < end and epoch == self.epoch:
                time.sleep(0.01)
            if epoch != self.epoch:
                stopped = f"step {done + 1}: the person pressed stop"
                log.append({"ok": False, "how": "", "note": "the person pressed stop", "ms": 1})
                break
            note = ""
            if starts:
                self.act(f"start {step['app']} {step.get('text', '')}")
                last = "w1"
                note = 'opened w9 "Private diary - Notes" diary'
            else:
                control = next((c for c in CONTROLS[last] if c[0] == step.get("ref")), None)
                if step.get("ref") and (control is None or control[2] != step["name"] or control[1] != step["role"]):
                    stopped = f"step {done + 1}: {step['ref']} is not there any more; look again"
                    log.append({"ok": False, "how": "", "note": "not there any more", "ms": 1})
                    break
                self.act(f"{step['act']} {step.get('name', 'window')} {step.get('text', '')}".rstrip())
                if control and step["act"] == "type":
                    control[3] = step["text"]
                if control and control[2] == "Open other":
                    note = 'opened w3 "Family photos - Chat" chatapp'
            log.append({"ok": True, "how": "value", "note": note, "ms": 1})
            done += 1
        return self.say(ident, **{"ok": not stopped, "done": done, "of": len(m["steps"]), "steps": log, **({"stopped": stopped} if stopped else {}), **self.look(last)})


def main():
    host = Host(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 0.0)
    line = threading.Condition()
    waiting = []

    def work():
        while True:
            with line:
                while not waiting:
                    line.wait()
                m, epoch = waiting.pop(0)
            host.handle(m, epoch)

    threading.Thread(target=work, daemon=True).start()
    for raw in sys.stdin:
        m = json.loads(raw)
        if m["cmd"] == "stop":
            host.epoch += 1
            host.say(m["id"], was_busy=True)
            continue
        with line:
            waiting.append((m, host.epoch))
            line.notify()


if __name__ == "__main__":
    main()
