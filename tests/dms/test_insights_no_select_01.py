"""INSIGHTS-NO-SELECT-01 (dms#647 AI-FLOOR-01): a reasoning preamble does not hide the SQL.

Seen in the DMS armed run on cortexgrade (hr08_gender_by_level,
rt04_q1_revenue_by_warehouse): the model answered, and Insights refused with
"CoT/route/improve exhausted horizon without ontology-valid SQL: no SELECT or
WITH query in model output". ``_unfenced`` tried keyword starts in text order
and stopped after ``_MAX_STARTS``. A preamble that says "with" or "select"
twenty times used the whole bound, so the SQL after it was never parsed.

A fenced ```sql block is taken first. Otherwise upper-case keywords and
keywords that open a line are tried first. The bound is unchanged. A query
earlier in the text that this order skips is still refused as a second
statement. When nothing is found, the reason is the one dms#783 copies onto
the ask-back: ``no SELECT or WITH query in model output``, plus the output's
shape in sizes only, never its text.

That the live replies had this shape is a claim until the next armed run shows
the shape note. The route test below proves the drop and the fix on
``/v1/insights``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from CortexOS.dms import sql_extract
from CortexOS.dms.sql_extract import extract_statement
from tests.dms import test_insights_caller_ontology as _base
from tests.dms.test_insights_caller_ontology import Q, _gen_prompts, _post, dms_body, space_ontology
from tests.dms.test_insights_caller_scope import _lake
from tests.dms.test_insights_with_extract import LEGIT_WITH

client = _base.client

#: Lower-case "with" and "select" mid-sentence, more than the start bound allows.
PREAMBLE = (
    "Plan: start with the schools, pair each with its scores, and select the "
    "Alameda rows. Then select the top math score with MAX. "
) * 6
assert len(sql_extract._START.findall(PREAMBLE)) > sql_extract._MAX_STARTS


def test_sql_after_a_long_preamble_is_extracted() -> None:
    got = extract_statement(PREAMBLE + "\n" + LEGIT_WITH)
    assert got.sql == LEGIT_WITH, got.reason


def test_sql_after_a_long_preamble_with_a_closing_note_is_extracted() -> None:
    got = extract_statement(PREAMBLE + "\n" + LEGIT_WITH + "\nThis returns one row.")
    assert got.sql == LEGIT_WITH, got.reason


def test_a_skipped_lower_case_query_before_the_sql_still_refuses() -> None:
    text = "you could select cdscode from bronze.schools, but\n" + LEGIT_WITH
    got = extract_statement(text)
    assert got.sql is None
    # In text order this was "(trailing WITH refused)". Either way, refused.
    assert got.reason.startswith("more than one statement in model output ("), got.reason


#: dms#783 puts this string on the ask-back and, with this PR, the shape after it.
NO_SQL = "no SELECT or WITH query in model output"


def test_no_sql_names_the_shape_and_never_the_text() -> None:
    secret_word = "Zanzibarquartz"
    got = extract_statement(PREAMBLE + f" {secret_word} has no query.")
    assert got.sql is None
    assert got.reason.startswith(NO_SQL + " ("), got.reason
    assert "SELECT/WITH words" in got.reason and "chars" in got.reason
    assert "fence marks" in got.reason
    assert secret_word not in got.reason and "Alameda" not in got.reason


def test_twenty_five_reasoning_lines_then_a_select_is_extracted() -> None:
    """25 lines, each with mid-sentence keywords, still past the 20-start bound."""
    lines = [
        f"Step {i}: start with the grain and select the measure for this pass."
        for i in range(25)
    ]
    prose = "\n".join(lines)
    assert len(lines) >= 25
    assert len(sql_extract._START.findall(prose)) > sql_extract._MAX_STARTS
    sql = "SELECT cdscode FROM bronze.schools"
    got = extract_statement(prose + "\n" + sql)
    assert got.sql == sql, got.reason


def test_fenced_sql_block_wins_over_prose_sql() -> None:
    prose_sql = "SELECT decoy FROM decoy_table"
    notes = "\n".join(
        f"Note {i}: compare with the prose select above before trusting it." for i in range(25)
    )
    fenced = f"```sql\n{LEGIT_WITH}\n```"
    got = extract_statement(prose_sql + "\n" + notes + "\n" + fenced)
    assert got.sql == LEGIT_WITH, got.reason
    # An earlier fence that is not SQL must not hide the ```sql block either.
    earlier = "```\nI will select a plan and start with the schema.\n```\n"
    got = extract_statement(earlier + prose_sql + "\n" + fenced)
    assert got.sql == LEGIT_WITH, got.reason


def test_hostile_size_is_still_bounded() -> None:
    got = extract_statement("WITH a AS (" * 20_000)
    assert got.sql is None and got.reason


def test_insights_returns_the_sql_after_a_long_preamble(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On /v1/insights, as DMS posts it: the SQL comes back intact and runs."""
    assert _lake().execute(LEGIT_WITH).fetchall() == [(640,)]
    res, prompts = _post(
        client, monkeypatch, dms_body(Q, space_ontology()), sql=PREAMBLE + "\n" + LEGIT_WITH
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert _gen_prompts(prompts)
    refused = str((body.get("generative") or {}).get("refuse_reason") or "")
    assert "no SELECT or WITH" not in refused, refused
    returned = body["query_sql"]
    assert returned and returned.upper().startswith("WITH ALAMEDA AS ("), body
    assert _lake().execute(returned).fetchall() == [(640,)]
    # Nothing is stated as a figure by Insights itself on this path.
    assert body["values"] == []
