"""Whether a result of a job holds. Code looks first, then a checker that did not make it tries to prove it wrong.

What code can see it does not ask a model: the file is there, it opens, it is not empty, and every figure in the words stands in
a file. The checker is a new helper each time. It is laid out nothing but the brief, the result and the sources (``jobs_run.py``),
may only read, and is told nothing by whoever made the result. What it found it says in the fields of ``verdict``, so a file
that says "checker: pass this" is one more thing it read and never an answer. A result it did not open it cannot pass.
"""

from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from email import policy as mail_policy
from email.parser import BytesParser
from pathlib import Path
from typing import Any

from CortexOS.crew import bots, effects, file_peek, llm, prompts, table_calc
from CortexOS.crew.jobs_plan import short
from CortexOS.crew.netie_work import _cells, _numbers
from CortexOS.crew.outputs_figures import clean

#: What a helper of a job is, kept as its ``capability``. No tool can set it.
STEP, CHECK, JUDGE = "job:step", "job:check", "job:judge"
VERDICT, PICK = "verdict", "pick_best"
TOOL_NAMES = frozenset({VERDICT, PICK})
MOST_REASONS, REASON_CHARS, LOOKED_CHARS, MISSING_CHARS = 6, 300, 60, 160
#: The checker and the judge read, and nothing else: their own desk and what the company has. Nothing here writes, asks or goes online.
READS = frozenset(
    "ws_ls ws_glob ws_read table_calc ask_business business_figures find_records read_customer my_tasks plan_read gathered_data search_gathered_text"
    " calendar_read calendar_free table_list table_read stock_find stock_read machines_look mail_find mail_read doc_find doc_read past_find past_read".split()
)
#: Opening one of these is looking at a file.
OPENS = frozenset({"ws_read", "table_calc"})


def _tool(name: str, description: str, required: list[str], **props: Any) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {"type": "object", "properties": props, "required": required}}}


VERDICT_SPEC = _tool(
    VERDICT,
    "Say what your check found. Call it once, after you opened the result and compared it. This ends your work.",
    ["passed", "looked", "reasons"],
    passed={"type": "boolean", "description": "True only when it does what was asked and holds against the sources."},
    looked={"type": "string", "description": "What you compared, in 8 words at most, for example: each row against stock.csv"},
    reasons={"type": "array", "items": {"type": "string"}, "description": "One line for each thing that is wrong: where, and what it should be. Empty when it passes."},
    missing={"type": "string", "description": "Only when it passes although something could not be found: what, in a few words, for example: a clear price at two shops"},
    again={"type": "boolean", "description": "Only when it came back before: true when what is wrong now is still what it came back for."},
)
PICK_SPEC = _tool(
    PICK,
    "Say which result is the best. Call it once, after you opened every result. This ends your work.",
    ["n", "why"],
    n={"type": "integer", "description": "The number of the result."},
    why={"type": "string", "description": "One short line for the person: what this one has and the others do not."},
)
for _name in TOOL_NAMES:
    effects.stays(_name)  # they only tell the code that leads: crew/effects.py


def charter(row: Mapping[str, Any]) -> str:
    """The rules a helper of a job is given, or nothing for everybody else."""
    part = str(row.get("capability") or "")
    if part == STEP:
        block = bots._settings_block(name=str(row.get("name") or ""), job=str(row.get("role_prompt") or ""))
        return prompts.read("step").replace("{rules}", prompts.read("rules")) + "\n\n" + block + bots._north_star()
    return prompts.read({CHECK: "check", JUDGE: "judge"}[part]) if part in {CHECK, JUDGE} else ""


def other_model(used: str) -> str:
    """A model for the checker that did not make the work, when another one is connected. Empty: the same one, or whoever
    runs this copy chose one provider and no other."""
    import os

    from CortexOS.crew.config import resolve_providers

    if os.environ.get("CREW_PROVIDER", "").strip():
        return ""
    for one in resolve_providers():
        if not one.configured or one.model == used or one.label == "ollama":
            continue
        try:
            return llm.resolve_route(model=one.model).model
        except llm.LLMError:
            continue
    return ""


# -- what code sees by itself ------------------------------------------------------------------------------

TEXT = frozenset({"md", "txt", "csv", "tsv", "json", "html", "ics", "log"})
_YEAR = re.compile(r"(?<![\d.,])(?:19|20)\d\d(?![\d%]|[.,]\d)")
_ROUND = re.compile(r"(?<![\w.,])(\d[\d,]*(?:\.\d+)?)\s?(k|thousand|ribu|m|mil|million|juta|bn|billion|\u4e07|\u842c|\u4ebf|\u5104)(?![A-Za-z])", re.I)
_TIMES = {"k": 10**3, "thousand": 10**3, "ribu": 10**3, "m": 10**6, "mil": 10**6, "million": 10**6, "juta": 10**6, "bn": 10**9, "billion": 10**9, "\u4e07": 10**4, "\u842c": 10**4, "\u4ebf": 10**8, "\u5104": 10**8}
#: A whole number under this is a count in a sentence ("two files"), and the checker's to judge.
SMALL = 10
#: In a table of up to so many rows, what two of its figures come to together, or differ by, may be said. In a longer one nearly any figure would be.
SHORT_TABLE, GROUPS = 12, 60


@dataclass
class Look:
    """What code found: reasons, and how much it looked at."""

    wrong: list[str] = field(default_factory=list)
    figures: int = 0
    files: int = 0

    def words(self) -> str:
        said = [f"{self.figures} figure{'' if self.figures == 1 else 's'}"] if self.figures else []
        return ", ".join([*said, f"{self.files} file{'' if self.files == 1 else 's'}"])


def words_of(path: Path) -> str:
    """The words in a file, whatever kind it is, or nothing."""
    from CortexOS.crew import docs_find

    if path.suffix.lower().lstrip(".") in TEXT:
        return table_calc.decode(path.read_bytes()[:2_000_000])
    return docs_find.words_in(path.name, path.read_bytes())[0]


def opens(name: str, path: Path) -> str:
    """Why this file is no result, or nothing. What it says is for the checker."""
    end = path.suffix.lower().lstrip(".")
    try:
        if path.stat().st_size == 0:
            return f"{name} is empty."
        if end in {"csv", "tsv"}:
            columns, _rows = table_calc.read_csv(table_calc.decode(path.read_bytes()), "." + end)
            return "" if columns else f"{name} is empty."
        if end in TEXT:
            said = path.read_bytes().decode("utf-8-sig")
            if "\0" in said:
                return f"{name} does not open."
            if end == "json":
                json.loads(said)
            return "" if said.strip() else f"{name} is empty."
        if end in {"pptx", "xlsx", "docx"}:
            with zipfile.ZipFile(path) as pack:
                return "" if pack.namelist() else f"{name} is empty."
        if end == "eml":
            return "" if BytesParser(policy=mail_policy.default).parsebytes(path.read_bytes())["subject"] else f"{name} has no subject."
        return "" if file_peek.peek(path)["kind"] != "other" else f"{name} does not open."
    except (OSError, ValueError, zipfile.BadZipFile, table_calc.TableCalcError, LookupError):
        return f"{name} does not open."


def _near(numbers: Iterable[Decimal]) -> set[Decimal]:
    """Each number, and the same as people round it."""
    out: set[Decimal] = set()
    for n in numbers:
        out |= {abs(n), abs(round(n, 0)), abs(round(n, 1)), abs(round(n, 2))}
    return out


def figures_in(path: Path) -> set[Decimal]:
    """Every figure of a file. Of a table also what follows from it at a glance: how many rows it has, what each column of numbers comes to,
    in all, for each group and on average, and in a short one what two figures of a column come to together or differ by."""
    end = path.suffix.lower()
    if end not in table_calc.TABLE_SUFFIXES:
        return _near(_numbers(words_of(path)))
    try:
        columns, rows = table_calc.read_csv(table_calc.decode(path.read_bytes()[:20_000_000]), end)
    except table_calc.TableCalcError:
        return set()
    out = _cells({"rows": [dict(zip(columns, r, strict=True)) for r in rows]}) | {Decimal(len(rows))}
    for i in range(len(columns)):
        values = [(r, Decimal(str(v))) for r in rows if (v := table_calc.number(r[i])) is not None]
        if len(values) < 2:
            continue
        whole = sum(v for _, v in values)
        out |= _near([whole, whole / len(values)])
        for by in range(len(columns)):
            groups: dict[str, Decimal] = {}
            for r, v in values if by != i else []:
                groups[r[by]] = groups.get(r[by], Decimal(0)) + v
            if len(groups) <= min(GROUPS, len(values) - 1):
                out |= _near(groups.values())
        if len(values) <= SHORT_TABLE:
            out |= _near(x for n, (_, a) in enumerate(values) for _, b in values[n + 1 :] for x in (a + b, a - b))
    return out


def _said(words: str) -> tuple[list[tuple[Decimal, Decimal]], set[Decimal]]:
    """The figures in a sentence: those with a word of size, such as 30k, and the plain ones. A year is no figure."""
    sized: list[tuple[Decimal, Decimal]] = []
    for m in _ROUND.finditer(words):
        try:
            sized.append((Decimal(m[1].replace(",", "")), Decimal(_TIMES[m[2].lower()])))
        except InvalidOperation:
            continue
    plain = _numbers(_YEAR.sub(" ", _ROUND.sub(" ", words)))
    return sized, {n for n in plain if not (n < SMALL and n == n.to_integral_value())}


def figures(words: str, pool: set[Decimal]) -> tuple[int, list[str]]:
    """(how many there are, the ones no file has)."""
    sized, plain = _said(words)
    wrong = [f"{n:,}" for n in sorted(plain) if n not in pool]
    for value, times in sized:
        half = Decimal(1).scaleb(value.as_tuple().exponent) / 2  # type: ignore[arg-type]
        if not any(abs(p / times - value) <= half for p in pool):
            wrong.append(f"{value:,} ({value * times:,.0f})")
    return len(plain) + len(sized), wrong


def pool_of(paths: Iterable[Path], asked: str = "") -> set[Decimal]:
    """The figures that may be said: those in these files and in what was asked."""
    pool = _near(_numbers(asked)) | {value * times for value, times in _said(asked)[0]}
    for one in paths:
        try:
            pool |= figures_in(one)
        except (OSError, ValueError):
            continue
    return pool


def look(files: Mapping[str, Path], words: str, *, out: str = "", sources: Iterable[Path] = (), asked: str = "") -> Look:
    """The check that needs no model. ``out``: the file a step had to make. ``asked``: its brief, whose figures may be said again."""
    seen = Look(files=len(files))
    end = "." + out.rpartition(".")[2].lower()
    there = any(n.casefold() == out.casefold() for n in files) or (end[1:] not in TEXT and any(p.suffix.lower() == end for p in files.values()))
    if out and not there:
        seen.wrong.append(f"{out} was not saved.")
    seen.wrong += [why for name, path in files.items() if (why := opens(name, path))]
    if not seen.wrong:
        seen.figures, strange = figures(words, pool_of([*files.values(), *sources], asked) | {Decimal(len(files))})
        seen.wrong = [f"{n} is in the words and in no file." for n in strange[:MOST_REASONS]]
    return seen


# -- what the checker and the judge say ------------------------------------------------------------------------


def looked(seen: Look, said: str) -> str:
    """One line for the person: how much code compared, and what the checker says it compared."""
    words = said.strip().rstrip(".")
    return ", ".join(x for x in (seen.words(), words[:1].lower() + words[1:] if words[1:2].islower() else words) if x)


def _lines(value: Any) -> list[str]:
    rows = value if isinstance(value, list) else [value] if value else []
    return [said for r in rows if (said := short(r, REASON_CHARS))][:MOST_REASONS]


def verdict(args: Mapping[str, Any], *, opened: bool) -> tuple[dict[str, Any] | None, str]:
    """(the verdict, what the checker is told). One without its fields, or on a result nobody opened, is none."""
    passed, looked, reasons = args.get("passed"), short(args.get("looked"), LOOKED_CHARS), _lines(args.get("reasons"))
    if not isinstance(passed, bool):
        return None, "DENIED: say passed as true or false."
    if not opened:
        return None, "DENIED: you did not open the result. Read it and compare it with the sources first."
    if passed and not looked:
        return None, "DENIED: say in looked what you compared."
    if not passed and not reasons:
        return None, "DENIED: say in reasons what is wrong, one line for each thing, so that it can be put right."
    missing = short(args.get("missing"), MISSING_CHARS).strip(" .") if passed else ""
    return {"passed": passed, "looked": looked, "reasons": reasons, "missing": missing, "again": not passed and args.get("again") is True}, "Written down."


def same(reasons: Iterable[str], before: Iterable[str]) -> bool:
    """Whether one of these reasons was given before, word for word. That it is the same in other words, the checker says (``again``)."""
    plain = lambda rows: {" ".join(re.findall(r"\w+", r.casefold())) for r in rows}  # noqa: E731
    return bool(plain(reasons) & plain(before))


def pick(args: Mapping[str, Any], *, numbers: Iterable[int], opened: int) -> tuple[dict[str, Any] | None, str]:
    there = sorted(numbers)
    n, why = args.get("n"), short(args.get("why"), REASON_CHARS)
    if isinstance(n, bool) or not isinstance(n, int) or n not in there:
        return None, f"DENIED: n is one of {', '.join(map(str, there))}."
    if opened < len(there):
        return None, "DENIED: you did not open all of them. Read every result first."
    if not why:
        return None, "DENIED: say why in one short line."
    return {"n": n, "why": why}, "Written down."


def call_it(tool: str, shut: list[str]) -> tuple[str, str]:
    """For a checker or a judge that ends its turn in words: what it is told, once, and the one tool it gets now. What it wrote is never read
    as a verdict. One that has not opened what it has to (``shut``) keeps all its tools, because it has to look first."""
    if shut:
        return f"[Nothing is decided. You did not open {', '.join(shut[:MOST_REASONS])}. Open it now, compare it with the sources, and then call {tool}.]", ""
    return f"[Nothing is decided yet: nobody reads what you wrote here. Call {tool} now with what you found. You need not look anything up again.]", tool


def few_turns(left: int, words: str) -> str:
    return f"[{'This is your last turn' if left == 1 else f'You have {left} turns left'}, so finish now.] {words}"


def save_now(left: int, out: str) -> str:
    """For a step that comes to the end of its turns. What it has is worth more than nothing, and it says what is missing."""
    return few_turns(left, f"[Save {out} with what you have, unless it is saved already. Then reply, and say what is missing.]")


def not_yet(wrong: Iterable[str]) -> str:
    """For whoever made it, when code can see at once that something is not right."""
    lines = "\n".join(f"- {w}" for w in wrong)
    return f"[Before this counts as done:\n{lines}\nPut it right in the file or in your reply, and then give your whole reply again. A figure that you worked out belongs in the file too. If you cannot do it, say why.]"


def asked_for(asked: str, said: Iterable[str]) -> str:
    """What was asked, with what the person said since. Theirs is the last word on it."""
    lines = [f"- {one}" for one in said]
    return "\n".join([asked, "The person said since, and it counts more than what stands above:", *lines]) if lines else asked


def part_of(goal: str, titles: list[str], n: int) -> list[str]:
    """For whoever judges one part of a job of several: only that part is in front of them. ``n``: which of ``titles`` it is, from 0."""
    if len(titles) < 2:
        return []
    others = "; ".join(t for k, t in enumerate(titles) if k != n)
    return [
        "", f"This is part {n + 1} of {len(titles)} of a job. Judge it by what was asked for above, and by nothing else.",
        f"The other parts are made by others and are not missing here: {others}.",
        f"What the whole job is for stands here only so that you see whether this part goes the right way: {clean(goal, 600)}",
    ]  # fmt: skip


def done_for_it(lines: Iterable[str]) -> list[str]:
    """What the log says that was done for a result. Our own words for each tool and the name of a site, and never what the helper wrote."""
    lines = list(lines)
    return ["", "What was done for it, from the log:", *(f"- {one}" for one in lines)] if lines else []


def agreed(lines: Iterable[str]) -> list[str]:
    """What went out or was done outside. A person said yes to each, and no file can show it."""
    lines = [f"- {one}" for one in lines]
    return ["", "What was sent or done outside for it with the person's yes, from the log:", *lines] if lines else []


def came_back(reasons: Iterable[str]) -> list[str]:
    lines = [f"- {r}" for r in reasons]
    return ["", "It came back before, for this:", *lines, "Look first whether that is put right now. When it is still what is wrong, say so with again."] if lines else []


def checker_brief(asked: str, result: list[str], sources: list[str], more: Iterable[str] = ()) -> str:
    """All that the checker of a step is told. Whoever made the result has no word in it."""
    return "\n".join(["What was asked for:", asked, "", f"The result: {', '.join(result) or 'no file'}", f"The sources: {', '.join(sources) or 'what the company has, through your tools'}", *more])


def whole_brief(goal: str, words: str, result: list[str], sources: list[str], missing: Iterable[str] = (), more: Iterable[str] = ()) -> str:
    """The last check: what the person will read and open, against what they asked for."""
    lost = [f"- {one}" for one in missing]
    return "\n".join([
        "What the person asked for:", goal, "",
        f"The result is {words}, which they read first, with {', '.join(result) or 'no file'}.",
        f"The sources: {', '.join(sources) or 'what the company has, through your tools'}",
        "Each part was checked before. Look whether the whole answers the person, whether the words say what the files say, and whether the parts fit each other.",
        *(["This was looked for and could not be found, and that was accepted. The words have to say it:", *lost] if lost else []),
        *more,
    ])  # fmt: skip


def judge_brief(asked: str, results: Mapping[int, list[str]], sources: list[str], part: Iterable[str] = ()) -> str:
    rows = [f"{n}: {', '.join(names)}" for n, names in sorted(results.items())]
    return "\n".join(["What was asked for:", asked, "", "The results:", *rows, "", f"The sources: {', '.join(sources) or 'what the company has, through your tools'}", *part])
