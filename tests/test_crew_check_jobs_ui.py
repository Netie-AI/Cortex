"""Jobs on the page that checks one by one, in a real browser and on the real engine: a person goes from Home through what waits,
and a job is one of these things. Only the AI model is a script (``tests/crew_jobs_model.py``). CI fails when a test here is skipped."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from CortexOS.crew import check, company
from tests.crew_jobs_model import MONTH, RACE_GOAL, Hold, step
from tests.test_crew_check_jobs import FILES, Shop, heard, twice
from tests.test_crew_jobs_ui import (  # noqa: F401 - browser is a fixture
    LAPTOP,
    PHONE,
    TABLET,
    Screen,
    browser,
)

SIZES = {"phone": PHONE, "tablet": TABLET, "laptop": LAPTOP}


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Shop]:
    with pytest.MonkeyPatch.context() as patch:
        made = Shop(tmp_path_factory.mktemp("shop"), patch)
        made.jobs, made.made = None, SimpleNamespace()  # type: ignore[attr-defined]
        yield made
        made.close()


@pytest.fixture
def shop(shared: Shop) -> Shop:
    """The shop with nothing that waits: what the test before left is accepted, stopped or done."""
    end = time.monotonic() + 20
    while left := [j["id"] for j in shared.owner.get("/crew/jobs").json()["jobs"] if j["state"] not in {"done", "stopped"}]:
        assert time.monotonic() < end, left
        for job in left:  # one that is being finished at this moment takes neither, so it is asked again
            for what in ("accept", "stop"):
                shared.owner.post(f"/crew/jobs/{job}/{what}")
    for t in company.live.find("tasks", limit=50)["items"]:
        if t["status"] != "done":
            assert shared.owner.patch(f"/crew/company/tasks/{t['id']}", json={"status": "done", "version": t["version"]}).status_code == 200
    shared.model.turns.clear()
    shared.model.plans.clear()
    return shared


@pytest.fixture
def open_(shop: Shop, browser: Any) -> Iterator[Callable[..., Screen]]:  # noqa: F811
    made: list[Screen] = []

    def one(**more: Any) -> Screen:
        made.append(Screen(shop, browser, **more))  # type: ignore[arg-type]
        made[-1].window.set_default_timeout(15000)
        return made[-1]

    yield one
    for s in made:
        s.window.close()
    assert not [w for s in made if not s.may_fail for w in s.wrong]


def late(title: str) -> str:
    return str(company.live.create("tasks", {"title": title, "due_on": "2020-01-01"}, "Olga")["id"])


def shown(s: Screen, title: str) -> str:
    """Waits until this is on the page and was there long enough to be read: a press before that does not count. Gives all of it."""
    s.until("(t) => document.querySelector('.ck-in h1')?.textContent === t", title)
    s.page.wait_for_timeout(420)
    return str(s.page.inner_text(".ck-main"))


def count(s: Screen) -> str:
    return str(s.page.inner_text(".ck-count b"))


def hit(s: Screen, what: str) -> None:
    s.page.click(f'[data-k="ck-{what}"]')


def fits(s: Screen, phone: bool) -> None:
    """Nothing is wider than the screen, one button is green, nothing lies over the count, and on a phone a finger hits each press."""
    page = s.page
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth && document.querySelector('.ck-body').scrollWidth <= innerWidth && document.querySelector('.ck-main').scrollWidth <= document.querySelector('.ck-main').clientWidth")
    assert page.locator(".btn--main:visible").count() == 1
    out = page.evaluate("() => { const r = document.querySelector('.ck-do').getBoundingClientRect(); return [...document.querySelectorAll('.ck-do .btn')].filter((b) => { const x = b.getBoundingClientRect(); return b.offsetParent && (x.right > innerWidth || x.bottom > innerHeight || x.top < r.top); }).map((b) => b.textContent); }")
    assert out == []
    if phone:
        assert page.evaluate("getComputedStyle(document.getElementById('bar')).backgroundColor") == "rgba(0, 0, 0, 0)", "the strip at the top would lie over where one is"
        small = page.evaluate("[...document.querySelectorAll('.ck-do .btn, .ck-top :is(a, button), .ck-files :is(a, button), .ck-main button')].filter((b) => b.offsetParent && b.getBoundingClientRect().height < 40).map((b) => b.outerHTML.slice(0, 120))")
        assert small == []


@pytest.mark.parametrize("size", ["phone", "laptop"])
def test_a_job_between_a_question_and_a_task(shop: Shop, open_: Any, size: str) -> None:
    ask = shop.run("Reply to the open questions. If you do not know something, ask me.", "needs_you")
    job = shop.run(MONTH, "ready", files=FILES, room=shop.chat)
    task = late("Call Mei about the keys")
    home, own, s = open_(), open_(), open_(size=SIZES[size])
    home.go("today", ".q li[data-id^=j]")
    own.go(f"jobs/{job['id']}", '.jb-foot[data-mode="accept"]')
    page = s.go("today", ".q li[data-id]")
    assert page.eval_on_selector_all(".q li[data-id]", "xs => xs.map((x) => x.dataset.id[0])") == ["q", "j", "t"], "the job of the question does not stand there a second time"
    if size == "phone":
        page.click(".q li[data-id] .q__b >> nth=0")
        page.click(".pre >> text=Review")
    else:
        page.click(".brief__check >> text=Review")
    question = ask["asks"][0]["card"]["question"]
    shown(s, question)
    assert count(s) == "1 of 3"
    if size == "phone":
        hit(s, "later")
    else:
        page.keyboard.press("j")
    text = shown(s, job["title"])
    page.wait_for_selector(".ck-files .jb-text h3:has-text('November on one page')")
    assert count(s) == "2 of 3" and page.inner_text(".ck-who b >> nth=0") == "Stock checker, Sales reader and 2 more" and page.inner_text(".ck-who .jb-state") == "Ready"
    assert MONTH in text and "sales.csv, stock.csv and late.csv" in text and job["result"]["words"].split("\n")[0] in text
    assert "Checked" in text and "each row against the files" in text and "Sent back once: Grout has 31" in text and "**" not in page.inner_text(".ck-main")
    assert page.inner_text('[data-k="ck-page"]') == "Open the job" and "Accept" in page.inner_text('[data-k="ck-yes"]')
    fits(s, size == "phone")
    s.shot(f"check-ready-{size}")
    hit(s, "yes")
    shown(s, "Call Mei about the keys")
    assert count(s) == "3 of 3" and page.inner_text(".ck-last").startswith(f"Yes {job['title']}") and shop.job(job["id"])["state"] == "done"
    home.page.wait_for_function("() => !document.querySelector('.q li[data-id^=j]')", timeout=12000)  # both by the bell: without it Home looks again after 25 seconds
    own.page.wait_for_selector('.jb-lead .jb-state[data-st="done"]', timeout=12000)
    hit(s, "yes")
    if size == "laptop":  # it was only skipped, so it comes once more
        shown(s, question)
        assert count(s) == "1 of 3"
        page.keyboard.press("e")
    page.wait_for_selector(".ck-in--end")
    end = page.inner_text(".ck-main")
    assert "That was everything." in end and job["title"] in end and "It is done." in end and "For later" in end
    assert company.live.get("tasks", task)["status"] == "done"


def test_a_plan_started_here_comes_back_as_a_result_in_the_same_round(shop: Shop, open_: Any) -> None:
    plan = shop.plan("A page about the new shop")
    late("Call Mei about the keys")
    s = open_()
    page = s.go("check", ".ck-in h1")
    text = shown(s, plan["title"])
    assert count(s) == "1 of 2" and page.inner_text(".ck-who .jb-state") == "Plan ready" and page.inner_text('[data-k="ck-page"]') == "Change the plan"
    assert page.eval_on_selector_all(".ck-plan ul", "xs => xs.map((x) => [...x.querySelectorAll('b')].map((b) => b.textContent))") == [["Read what is there", "Work it out"], ["Write it on one page"]], "what runs side by side stands in one box"
    assert "Sales reader" in text and "Stock checker" in text and "Writer" in text
    fits(s, False)
    page.keyboard.press("y")
    shown(s, "Call Mei about the keys")
    shop.until(plan["id"], "ready")
    page.keyboard.press("y")
    text = shown(s, plan["title"])
    assert count(s) == "3 of 3" and page.inner_text(".ck-who .jb-state") == "Ready" and "Checked" in text
    page.keyboard.press("y")
    page.wait_for_selector(".ck-in--end")
    assert page.locator(".ck-in--end > .part .ck-end li").count() == 3 and shop.job(plan["id"])["state"] == "done"


def test_a_long_wish_takes_three_lines_until_somebody_wants_all_of_it(shop: Shop, open_: Any) -> None:
    """In Chinese a line holds fewer letters, so letters are not counted."""
    long, short = shop.plan("十一月门店结算：把三家分店的销售、库存和欠款核对清楚，列出必须马上补的货，给拖欠的客户各写一封客气的提醒信，最后整理成老板一分钟就能看完的一页纸。" * 2), shop.plan("The prices of the port. We need them on Monday.")
    s = open_(size=PHONE)
    page = s.go(f"check?at=job/{long['id']}", ".ck-asked")
    shown(s, long["title"])
    lines = "() => { const q = document.querySelector('.ck-asked'); return Math.round(q.clientHeight / parseFloat(getComputedStyle(q).lineHeight)); }"
    assert page.evaluate(lines) == 3
    page.click("text=Show all of it")
    assert page.evaluate(lines) > 5 and page.locator("text=Show all of it").count() == 0
    s.go(f"check?at=job/{short['id']}", ".ck-asked")
    shown(s, short["title"])
    assert page.evaluate(lines) <= 2 and page.locator("text=Show all of it").is_hidden()


def test_a_start_is_taken_back_and_the_job_stops(shop: Shop, open_: Any) -> None:
    plan = shop.plan("A page about the old shop")
    late("Call Mei about the keys")
    shop.model.turns["Sales reader"] = [[hold := Hold("Later.")]]
    s = open_()
    page = s.go("check", ".ck-in h1")
    shown(s, plan["title"])
    hit(s, "yes")
    shown(s, "Call Mei about the keys")
    assert shop.job(plan["id"])["state"] == "working"
    page.click('[data-k="ck-back"]')
    page.wait_for_selector("#said:has-text('Taken back')")
    assert shop.job(plan["id"])["state"] == "stopped" and shown(s, "Call Mei about the keys")
    hold.go()


def test_a_plan_somebody_changed_meanwhile_is_shown_again_before_it_starts(shop: Shop, open_: Any) -> None:
    plan = shop.plan("Compare tile prices with three suppliers")
    s = open_()
    s.may_fail = True  # the browser writes a line for the press that was refused
    page = s.go("check", ".ck-in h1")
    shown(s, plan["title"])
    steps = [{k: x[k] for k in ("key", "title", "brief", "who", "needs", "out")} for x in plan["steps"]]
    steps[0]["title"] = "Read the three offers"
    assert shop.ben.put(f"/crew/jobs/{plan['id']}/steps", json={"seal": plan["seal"], "steps": steps}).status_code == 200
    page.keyboard.press("y")
    page.wait_for_selector(".ck-say")
    assert page.inner_text(".ck-say") == check.CHANGED and "Read the three offers" in page.inner_text(".ck-plan") and shop.job(plan["id"])["state"] == "plan"
    page.wait_for_timeout(420)
    page.keyboard.press("y")
    page.wait_for_selector(".ck-in--end")
    assert shop.job(plan["id"])["started_at"]


def test_what_the_checker_is_not_sure_about_comes_one_after_the_other(shop: Shop, open_: Any) -> None:
    job = shop.run("New prices, not sure about any of them", "needs_you")
    end = time.monotonic() + 20
    while sum(x["state"] == "needs_you" for x in shop.job(job["id"])["steps"]) < 2 and time.monotonic() < end:
        time.sleep(0.02)
    shop.model.turns["checker"] = [[hold := Hold("Later.")]]  # so that what is sent back is not settled again before the end of this test
    s = open_(size=PHONE)
    page = s.go("today", ".q li[data-id]")
    page.click(".q li[data-id^=j] .q__b")
    page.click(".pre >> text=Review")
    text = shown(s, job["title"])
    assert "Seven rows have no source" in text and page.inner_text(".jb-odd__s") == "Read what is there" and page.inner_text(".ck-who b >> nth=0") == "Sales reader"
    assert "Send back: Sales reader goes on with your line. Without one a new helper begins again." in page.inner_text(".ck-will"), "what sending back does is said before it is pressed"
    assert "Not sure after" in page.inner_text(".jb-odd h3")
    fits(s, True)
    s.shot("check-doubt-phone")
    hit(s, "yes")
    s.until("() => document.querySelector('.jb-odd__s')?.textContent === 'Work it out'")
    assert page.inner_text(".ck-say") == "Kept. There is one more." and count(s) == "1 of 1"
    page.wait_for_timeout(420)
    hit(s, "no")
    page.wait_for_selector('.ck-ask textarea[placeholder="What should it do?"]')
    assert page.evaluate("document.activeElement.matches('.ck-ask textarea')") and page.locator(".ck-ask small").count() == 0
    assert page.inner_text(".ck-ask label").strip() == f"{shop.job(job['id'])['steps'][1]['who']['name']} goes on with your line. Without one a new helper begins again."
    high = page.locator(".ck-ask textarea").bounding_box()["height"]
    s.shot("check-doubt-line-phone")
    page.keyboard.type("Leave the seven out.")
    assert high >= 44 and page.locator(".ck-ask textarea").bounding_box()["height"] == high, "the first letter moves nothing"
    page.click(".ck-ask button:has-text('Send back')")
    page.wait_for_selector(".ck-in--end")
    assert "You sent back" in page.inner_text(".ck-main") and "Leave the seven out." in page.inner_text(".ck-main") and [x["state"] for x in shop.job(job["id"])["steps"]] in (["done", "working", "waiting"], ["done", "checking", "waiting"])
    hold.go()


def test_what_came_back_twice_is_sent_back_by_keys_with_a_line_or_without(shop: Shop, open_: Any) -> None:
    """The same reason twice: a person is asked, and sees that it was tried and what to do now. N, a line, Enter."""
    s = open_()
    for goal, line in (("One line for the sign at the door, please", "Leave the second line out."), ("One line for the sign at the till, please", "")):
        job = twice(shop, goal)
        page = s.go(f"check?at=job/{job['id']}", ".ck-main h1")
        assert "Not sure after 2 tries" in shown(s, job["title"]) and page.inner_text(".jb-odd li") == "One line has no source."
        page.keyboard.press("n")
        page.wait_for_selector(".ck-ask textarea")
        page.keyboard.type(line)
        page.keyboard.press("Enter")
        now = shop.until(job["id"], "ready")
        assert len(now["steps"][0]["tries"]) == 3 and (len(heard(shop)) == 3 if line else len(heard(shop)) == 1), "who did it goes on with a line; without one a new helper begins"
        assert not line or line in heard(shop)[-1]


def test_what_is_opened_from_the_end_is_answered_by_keys_again(shop: Shop, open_: Any) -> None:
    """After "That was everything" the keys were dead for good, and N, which is "no" here, led away to another page."""
    s = open_()
    late("Call the bank")
    page = s.go("check", ".ck-main h1")
    for bring in ("take back", "by its address"):
        shown(s, "Call the bank")
        page.keyboard.press("y")
        page.wait_for_selector(".ck-in--end")
        if bring == "take back":
            page.click(".ck-end button:has-text('Take back')")
    second = late("Pay the port")
    page = s.go(f"check?at=task/{second}", ".ck-main h1")
    shown(s, "Pay the port")
    assert page.locator(".ck.is-end").count() == 0
    page.keyboard.press("y")
    page.wait_for_selector(".ck-in--end:has-text('Pay the port')")
    job = twice(shop, "One line for the sign at the stairs, please")
    page = s.go(f"check?at=job/{job['id']}", ".ck-main h1")
    shown(s, job["title"])
    page.keyboard.press("n")
    page.wait_for_selector(".ck-ask textarea")
    assert page.evaluate("location.hash").startswith("#/check")


def test_who_has_gone_on_is_not_taken_back_by_a_late_answer(shop: Shop, open_: Any) -> None:
    """A yes is given, and before the server has written it down the address asks for something else, from the chat beside it. That
    stays, and so does the field that was opened there."""
    first, held = late("Pay the port"), []
    job = twice(shop, "One line for the sign at the lift, please")
    s = open_()
    page = s.go(f"check?at=task/{first}", ".ck-main h1")
    shown(s, "Pay the port")
    page.route("**/crew/check/said", lambda r: held.append(r) if r.request.method == "POST" else r.continue_())
    page.keyboard.press("y")
    for _ in range(200):
        if held:
            break
        page.wait_for_timeout(30)
    page = s.go(f"check?at=job/{job['id']}", ".ck-main h1")
    shown(s, job["title"])
    page.keyboard.press("n")
    page.wait_for_selector(".ck-ask textarea")
    page.keyboard.type("Leave it")
    held[0].continue_()
    page.wait_for_timeout(900)
    assert page.inner_text(".ck-in h1") == job["title"] and page.input_value(".ck-ask textarea") == "Leave it"


def test_what_somebody_else_answered_before_it_moves_nobody(shop: Shop, open_: Any) -> None:
    """The first of three is passed over. Then somebody else answers it: the second one stays on the screen."""
    ids = [late(t) for t in ("Call Mei", "Pay the port", "Order grout")]
    s = open_()
    page = s.go("check", ".ck-main h1")
    names = []
    for _ in ids:
        names.append(page.inner_text(".ck-in h1"))
        page.keyboard.press("ArrowRight")
        s.until("(t) => document.querySelector('.ck-in h1').textContent !== t", names[-1])
    page.keyboard.press("ArrowRight")
    shown(s, names[1])
    row = next(t for t in company.live.find("tasks", limit=50)["items"] if t["title"] == names[0])
    assert shop.ben.patch(f"/crew/company/tasks/{row['id']}", json={"status": "done", "version": row["version"]}).status_code == 200
    page.evaluate("Co.refresh()")  # as when Netie changes something in the chat beside it: the list is read again
    s.until("() => document.querySelector('.ck-count b').textContent.endsWith('of 2')")
    page.wait_for_timeout(300)
    assert page.inner_text(".ck-in h1") == names[1] and count(s) == "1 of 2"


def test_what_did_not_finish_is_on_the_list_until_somebody_looked(shop: Shop, open_: Any) -> None:
    both = [shop.run("Read the old invoices. They may break.", "failed"), shop.run("The scales may break", "failed")]
    s = open_()
    page = s.go("today", ".q li[data-id^=j]")
    page.click(".brief__check >> text=Review")
    page.wait_for_selector(".ck-in h1")
    job, other = sorted(both, key=lambda j: j["title"] != page.inner_text(".ck-in h1"))  # they broke off in the same second
    text = shown(s, job["title"])
    assert count(s) == "1 of 2" and text.count(job["steps"][0]["why"]) == 1 and page.inner_text(".ck-who .jb-state") == "Not finished"
    fits(s, False)
    hit(s, "yes")
    shown(s, other["title"])
    assert [len(x["tries"]) for x in shop.until(job["id"], "failed")["steps"][:2]] == [2, 2], "both of its steps ran again, with one press"
    hit(s, "page")
    page.wait_for_selector(".page--job .jb-row")
    page.go_back()  # and back on the same thing, at the same place
    shown(s, other["title"])
    assert count(s) == "2 of 2"
    s.go("today", ".q li[data-id^=j]")
    assert s.texts(".q li[data-id^=j] b") == [job["title"]], "it broke off once more, so it is there again. The other was looked at on its page"


def test_the_yes_a_helper_of_a_job_waits_for_is_on_home_and_here(shop: Shop, open_: Any) -> None:
    job = shop.run("What the port charges. Look up the tariff.", "needs_you")
    s = open_()
    page = s.go("today", ".q li[data-id]")
    assert page.eval_on_selector_all(".q li[data-id]", "xs => xs.map((x) => x.dataset.id[0])") == ["a"]
    assert page.inner_text("#railJobs") == "1" and f"works on {job['title']}" in page.inner_text(".pre") and page.locator(".pre >> text=Allow").count() >= 1
    page.click(".pre >> text=Review")
    shown(s, job["asks"][0]["card"]["title"])
    assert f"The job: {job['title']}" in page.inner_text(".ck-side")
    page.keyboard.press("y")
    page.keyboard.press("y")  # what a helper wants to do needs the key twice
    page.wait_for_selector(".ck-in--end")
    assert shop.until(job["id"], "ready", "needs_you")["asks"] == []


def test_a_race_and_several_files_and_the_keys_stay_with_what_has_them(shop: Shop, open_: Any) -> None:
    race = shop.run(RACE_GOAL, "ready", mode="race")
    shop.model.plans.append({"title": "Two lists", "steps": [step("a", "The first list", "Sales reader", "first.md", "Write the first."), step("b", "The second list", "Writer", "second.md", "Write the second.")]})
    two = shop.run("Two lists for the van, one for each trip", "ready")
    s = open_(size=TABLET)
    page = s.go(f"check?at=job/{race['id']}", ".ck-in h1")
    best = next(t for t in race["steps"][0]["tries"] if t["n"] == race["steps"][0]["picked"])
    text = shown(s, race["title"])
    assert f"3 tried. {best['who']['name']} was picked." in text and best["words"] in text
    fits(s, False)
    page.keyboard.press("j")
    shown(s, two["title"])
    page.wait_for_selector(".ck-files [role=tab]")
    assert s.texts(".ck-files [role=tab]") == ["first.md", "second.md"]
    at = count(s)
    page.focus(".ck-files [role=tab][aria-selected=true]")
    page.keyboard.press("ArrowRight")
    page.wait_for_selector(".ck-files .jb-text h3:has-text('Second')")
    assert page.inner_text(".ck-in h1") == two["title"] and count(s) == at, "the arrow was for the row of files"
    page.click(".ck-files [aria-label='Open second.md']")
    page.wait_for_selector(".jb-big .jb-text h3:has-text('Second')")


def test_who_may_only_look_presses_nothing(shop: Shop, open_: Any) -> None:
    job, plan = shop.run("A list of the keys", "ready"), shop.plan("A list of the doors")
    s = open_(who=shop.vic)
    page = s.go(f"check?at=job/{plan['id']}", ".ck-in h1")
    for title in (plan["title"], job["title"]):
        shown(s, title)
        assert page.locator('[data-k="ck-yes"], [data-k="ck-no"]').count() == 0 and page.inner_text('[data-k="ck-page"]') == "Open the job" and "Not yours to answer" in page.inner_text(".ck-side")
        page.keyboard.press("y")
        page.keyboard.press("j")
    assert [shop.job(j["id"])["state"] for j in (job, plan)] == ["ready", "plan"]


def test_the_whole_list_has_each_group_once_and_no_stray_word(shop: Shop, open_: Any) -> None:
    shop.run("A list of the lamps", "ready")
    shop.plan("A list of the windows")
    late("Call Mei about the keys")
    s = open_()
    page = s.go("check/all", ".ck-all li button")
    assert s.texts(".ck-all__g") == ["Waiting for your answer", "Ready for you", "Late"] and page.inner_text(".page__in").strip().endswith("Late\nCall Mei about the keys\nT-" + page.inner_text(".ck-all li:last-child small").split("-")[-1])


def test_a_race_without_a_winner_is_picked_on_its_own_page(shop: Shop, open_: Any) -> None:
    shop.model.picks += ["I cannot say."] * 4
    job = shop.run("One more line for the shop window. It must work in Malay too.", "needs_you", mode="race")
    shop.model.picks.clear()
    s = open_()
    page = s.go("check", ".ck-in h1")
    text = shown(s, job["title"])
    assert "3 tried." in text and "was picked" not in text and page.inner_text(".btn--main:visible") == "Pick one" and page.locator('[data-k="ck-yes"]').count() == 0
    s.shot("check-race-without-a-winner")
    hit(s, "page")
    page.wait_for_selector(".jb-try >> text=Use this one")
    assert page.inner_text(".page--job").count("The judge did not pick one") == 1 and "3 tried" in page.inner_text(".jb-row__n")
    s.shot("race-without-a-winner")
    page.click(".jb-try >> text=Use this one >> nth=0")
    shop.until(job["id"], "ready", "working", "checking")
