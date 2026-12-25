"""The small window of the link program, drawn on a stand-in for tkinter that knows which options each widget has.

There is no tkinter where these tests run, so nobody has seen this window here: they show what it says and what its buttons do, not
how it looks.
"""

from __future__ import annotations

import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from CortexOS.crew import laptop_link
from CortexOS.crew.laptop_link import Link, Question, TkFace

BOTH = {"bg", "fg", "font", "text", "padx", "pady", "width", "relief", "bd", "command"}
OPTIONS = {
    "Frame": {"bg", "width", "padx", "pady"}, "Label": BOTH | {"justify", "anchor", "wraplength"}, "Button": BOTH, "Entry": {"font", "width", "bg", "fg"},
    "Checkbutton": BOTH | {"variable", "anchor"}, "Menu": {"tearoff"},
}  # fmt: skip


class Root:
    def __init__(self) -> None:
        self.kids: list[Any] = []
        self.later: list[Callable[[], Any]] = []
        self.gone = self.topmost = False
        self.name, self.where = "", ""

    def title(self, words: str) -> None:
        self.name = words

    def attributes(self, name: str, value: bool) -> None:
        assert name == "-topmost"
        self.topmost = value

    def configure(self, **opts: Any) -> None:
        assert set(opts) <= {"bg", "padx", "pady"}

    def after(self, ms: int, run: Callable[[], Any]) -> None:
        assert ms < 1000
        self.later.append(run)

    def geometry(self, words: str) -> None:
        self.where = words

    def destroy(self) -> None:
        self.gone = True

    def resizable(self, *_a: bool) -> None: ...
    def protocol(self, *_a: Any) -> None: ...
    def deiconify(self) -> None: ...
    def lift(self) -> None: ...
    def update_idletasks(self) -> None: ...
    def winfo_x(self) -> int: return 1500  # noqa: E704
    def winfo_y(self) -> int: return 800  # noqa: E704
    def winfo_width(self) -> int: return 340  # noqa: E704
    def winfo_height(self) -> int: return 120  # noqa: E704
    def winfo_reqwidth(self) -> int: return 320  # noqa: E704
    def winfo_reqheight(self) -> int: return 200  # noqa: E704
    def winfo_screenwidth(self) -> int: return 1920  # noqa: E704
    def winfo_screenheight(self) -> int: return 1080  # noqa: E704


def widget(kind: str) -> type:
    class Widget:
        def __init__(self, into: Any, **opts: Any) -> None:
            assert set(opts) <= OPTIONS[kind], set(opts) - OPTIONS[kind]
            self.kind, self.opts, self.kids, self.typed, self.keys = kind, opts, [], "", {}
            into.kids.append(self)
            self.into = into

        def pack(self, **opts: Any) -> None:
            assert set(opts) <= {"fill", "side", "padx", "pady"}

        def destroy(self) -> None:
            self.into.kids.remove(self)

        def bind(self, key: str, run: Callable[[Any], Any]) -> None:
            self.keys[key] = run

        def get(self) -> str:
            return self.typed

        def focus_set(self) -> None: ...
        def add_command(self, label: str, command: Callable[[], Any]) -> None:
            self.kids.append(types.SimpleNamespace(kind="Item", opts={"text": label, "command": command}, kids=[]))

        def add_separator(self) -> None: ...
        def tk_popup(self, *_a: int) -> None: ...
        def winfo_rootx(self) -> int: return 0  # noqa: E704
        def winfo_rooty(self) -> int: return 0  # noqa: E704

    return Widget


class Var:
    def __init__(self, _root: Any, value: bool) -> None:
        self.value = value

    def get(self) -> bool:
        return self.value


@pytest.fixture()
def note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    fake = types.ModuleType("tkinter")
    for name in OPTIONS:
        setattr(fake, name, widget(name))
    fake.Tk, fake.BooleanVar = Root, Var  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tkinter", fake)
    link = Link(tmp_path / "l", "https://netie.example")
    face = TkFace(link)
    face.tick()
    return face


def turn(note: Any) -> None:
    now, note.root.later = note.root.later, []
    assert len(now) == 1, "one clock, not more"
    now[0]()


def every(at: Any) -> list[Any]:
    return [x for k in at.kids for x in (k, *every(k))]


def words(note: Any) -> str:
    return "\n".join(str(w.opts.get("text", "")) for w in every(note.root))


def press(note: Any, text: str) -> None:
    next(w for w in every(note.root) if w.opts.get("text") == text).opts["command"]()
    turn(note)


def paired(note: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    def pair(_code: str) -> str:
        laptop_link.keep(note.link.key_path, {"server": "https://netie.example", "laptop": "x", "key": "K" * 43})
        note.link.load()
        return ""

    monkeypatch.setattr(note.link, "pair", pair)
    press(note, "Link this laptop")
    note.link.back = True


def test_from_the_code_to_pause(note: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    assert note.root.topmost and note.root.name == "Netie Crew on this laptop" and note.root.where == "340x200+1564+792"
    assert "https://netie.example" in words(note) and "Type the code from the page" in words(note)
    press(note, "Link this laptop")
    assert "A code has 9 letters" in words(note), "a mistake is said, not hidden"
    paired(note, monkeypatch)
    assert "only what you tick" in words(note)
    tick = next(w for w in every(note.root) if w.kind == "Checkbutton" and w.opts["text"] == "Excel")
    tick.opts["variable"].value = True
    tick.opts["command"]()
    press(note, "Done")
    assert note.link.rules.programs == ["excel"] and "Helpers may see: Excel" in words(note) and "On. Nothing is happening" in words(note)
    press(note, "Pause")
    assert note.link.rules.paused and "Paused" in words(note)
    press(note, "Go on")
    assert not note.link.rules.paused
    press(note, "More")
    items = [w.opts["text"] for w in every(note.root) if w.kind == "Item"]
    assert items == ["Ask here too before every list of steps", "Start with Windows", "What it did", "Un-pair this laptop", "End"]


def test_work_is_shown_with_stop(note: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    paired(note, monkeypatch)
    note.choosing = True
    note.link.said = ["Stock helper, with the yes of Mei", "In Stock.xlsx - Excel (excel):", '1. Press the button "Save"']
    assert note.link.drawn != note.link.said
    turn(note)
    assert note.link.drawn == note.link.said and '1. Press the button "Save"' in words(note) and "Esc stops it too." in words(note)
    press(note, "Stop")
    assert note.link.halt.is_set() and "Stopping" in words(note)


def test_a_question_and_no_answer(note: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    paired(note, monkeypatch)
    note.link.want("chrome")
    turn(note)
    assert "May helpers see and use Chrome?" in words(note)
    press(note, "Yes")
    assert note.link.rules.programs == ["chrome"] and note.link.answers == {"chrome": True}
    note.link.want("word")
    note.link.question.asked.steady -= laptop_link.HERE_S + 1
    turn(note)
    assert "May helpers see and use" not in words(note) and note.link.answers["word"] is False
    late = Question("x", [])
    late.asked.steady -= laptop_link.HERE_S + 1
    late.answer(True)
    assert late.yes is False, "a yes that comes too late is none"


def test_what_could_not_be_drawn_counts_as_not_shown(note: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    paired(note, monkeypatch)
    note.link.said = ["steps"]
    before = note.link.faced
    monkeypatch.setattr(note, "draw", lambda _v: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        turn(note)
    assert note.link.faced == before and note.link.drawn != ["steps"] and len(note.root.later) == 1


def test_closing_the_note_ends_the_link(note: Any) -> None:
    note.close()
    assert note.link.over.is_set() and note.root.gone


def test_a_path_that_windows_can_read_in_every_language(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\\u5f20\u4f1f\\AppData\\Local")
    assert laptop_link._from_env("C:\\Users\\\u5f20\u4f1f\\AppData\\Local\\Netie\\laptop\\laptop_link.py") == "%LOCALAPPDATA%\\Netie\\laptop\\laptop_link.py"
    assert laptop_link._from_env("C:\\Python313\\pythonw.exe") == "C:\\Python313\\pythonw.exe"
    for bad in ('C:\\a"b', "C:\\a%PATH%", "C:\\\u5f20\\x"):
        with pytest.raises(laptop_link.Refused):
            laptop_link._from_env(bad)
