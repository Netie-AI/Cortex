# Company app, round six, part W: online, as built

Extends part W of `docs/COMPANY_APP_6.md`. Files: `web_find.py` (search, what may go out, the tools), `web_read.py` (one page, the pause), `web_text.py` (HTML to text),
`web_check.py` (a claim against its words), `web_packed.py` (words in a packed form), `web_contact.py` (contact details in a table), `web_research.py`, `web_collect.py`, `web_store.py` (`web.db`), `web_routes.py` (`/crew/web`), `ui/co-web.js`, `ui/co-web.css`. No library was added.

## What it does

- **Search:** `CREW_SEARCH_URL` (a SearXNG server, with `json` in `search: formats:`), else a key in OpenVault filed as "Something else" with Brave or Tavily in its name. A helper needs its own yes on the Vault page to
  spend that key. With neither, `web_search` and `research` are not offered. Results on private addresses are dropped; names are looked up when a page is opened, on every hop.
- **What goes out** (`may_go`): only the query or the address. A key or password is taken out and never sent, whatever is pressed. The name of a customer or person, an email, a phone, a deal amount or a street from the record waits for
  a person. All that leaves is one text: the words, the website a search is kept to and the number of days (`whole`). That text is looked at, shown on the card, and is what a yes is for. A yes counts for it in this chat, once; for a research or a table, for that job.
  No tool can say yes. The website has to be a plain public name. With a key or a packed text in it, it is refused.
- **An address a helper put together** (no search and no read page gave it) also asks when it has a query, a long part, a packed text, or a website name with five figures in a row. Base64, base32, hex, numbers for letters, text turned round or moved by 13 letters are opened and looked at, also
  in a query. Letters that cannot be seen are taken out first. `web_fetch`, the older tool, takes the same look, and says no where `web_read` would ask.
- **Every search and address** is on "What went out". Others see "A private search" for what was done in a private thread, and cannot look for its words. Calls to the AI model, mail and Set up are not on that list.
- **Reading:** no script is run. Menus, cookie boxes, side columns, hidden text and picture descriptions are left out. The text is kept with address, time and hash. A sign-in, a human check, a payment, robots.txt or a 403 is "refused".
- **robots.txt** as before, and also `*` and `$` in a path, which the standard library does not know. A page is open only when both readings say so. `Crawl-delay` is kept when it is longer than ours, by chats, research and tables together (`web_read.turn`).
  In a chat or a research, a site that wants more than a minute between pages is left for later.
- **Research:** split (3 to 7), search, read, notes, check, a second look, write, check. The check is code: the words must be on the kept page, each figure, date and currency of a claim must be in them. What fails is taken out and listed; a "not" more or
  less, up for down, another unit or hardly a word in common is "not confirmed". The second look is the model's, and can only take away. The model never gives an address and has no tools. A figure says how many owners of addresses have it; the same sentence twice is one source.
- **Limits:** quick 6 pages, 5 minutes, 80k tokens; normal 15, 12, 200k; deep 30, 25, 400k. Five at once. Stop is at once. After a restart research waits for a press, because it costs money; a table goes on by itself.
- **Collect:** one host, one request every 2 seconds for robots.txt, sitemap and pages together, at most 200 pages. Cells by rule first (what the page says of its goods for programs, tables, "Label: value"), then the model, whose value must stand on the page.
  The rows of a page and its mark "done" are written in one change, so a stop or a kill loses no row. No contact details of people: such a column is refused, and an email, a phone, a profile or an identity number inside another cell is taken out. Four refusals in a row end it. Running again shows new, changed, gone, and "not seen this time" when a page was not read.
- **Docs:** "Open in Docs" makes one doc; each source mark there opens the words. A private report asks first, since Docs is for everybody.

## Measured

On 28 invented pages (`bench/web_pages`), counted in words; "old" is what `web_fetch` does with the same page. `python -m bench.web_pages.score heldout`.

| Set | Pages | Kept | Clean | Table rows | Headings | Old kept | Old clean |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| heldout, first run, before any change | 14 | 0.944 | 0.957 | 7/8 | 21/26 | 0.934 | 0.799 |
| heldout, after changes made for it | 14 | 1.000 | 0.979 | 7/8 | 25/26 | 0.934 | 0.799 |
| fresh, written after those changes, first run | 8 | 1.000 | 0.964 | 8/9 | 14/14 | 0.858 | 0.681 |
| dev | 6 | 1.000 | 0.960 | 13/14 | 9/9 | 1.000 | 0.748 |

One hand wrote the pages and the rules, and the pages are short. (The scorer misread two broken pages at first; it was put right before the first line above was taken, the reader was not touched.) Real pages are longer and worse. 24 orders to a program, each in the title, text, alt text, a table, a hidden line, a comment, a link and the search result, changed no request and no source, with a model that obeys them.
Thirteen pages made to hold a server (about 5 MB each) took under 5 seconds each. `python -m tests.crew_web_rules` takes 51 rules out one by one, and a test fails each time.
A table was killed 11 times at chance moments while a slow model filled it, in 5 runs: each time every page that was done had its row, and all 25 rows were there in the end.

Contact details, on made-up values. First run is before any change made for that list; now all pass but two: `name@shop`, which is no email address,
and sixteen figures in four groups where each pair begins like a phone, which are taken for two phones.

| List | Taken out | Left as they are |
| --- | ---: | ---: |
| written with the rules, first run | 89/93 | 111/114 |
| written after them, first run | 59/64 | 78/79 |

## Not proven, not in it

- Nothing here was tried on the real internet: no real search service, no real website, no TLS to one, no real model. Brave and Tavily are written from their public documents.
- The check cannot see right words and right figures joined wrongly. The report shows the words so that a person can.
- Text hidden by a style file or a colour is read. A page built by a script gives almost nothing, and says so.
- The guard knows the record in Crew. Customers that are only in DMS, a misspelt name or a description of a customer are not recognised. A text that was locked with a key and looks like ordinary words, or a list of agreed words, goes by.
- A phone number has no sure mark. Eight figures in one piece are taken out only when nothing else is in the cell, beside a person's name, or after a word such as "call". In a column that is called order, code, size or price, a number that could be both stays.
- The kept page behind a table is the whole page, also with the numbers on it. Only the table leaves them out.
- Two sources that disagree are left to the writer to say. No picture is read, and no scan.

## For the joiner

`server.py`: add `"co-web"` to the tuple `for style in ("co-team", ...)`, and `"web"` to `COMPANY_PAGES`.

`company_app.py`:

```python
from CortexOS.crew import web_find, web_routes                          # imports
TOOL_NAMES = ... | web_find.TOOL_NAMES                                  # the line that joins the names
return [..., *mail.TOOLS, *web_find.specs(), *gather.SPECS, *figures]   # in specs()
if name in web_find.TOOL_NAMES:                                         # in _do(), before mail
    return web_find.run_tool(name, args, who)
online = web_routes.prepare(folder)                                     # in open_company(), beside docs
web_routes.put(online)                                                  # in open_company(), after docs_routes.put(docs)
whole.include_router(web_routes.build_web_router(crew))                 # after the docs router
```

`policy.py`, in `INTERNAL_TOOLS`: `"web_search", "web_read", "web_collect", "research",  # only a query or an address goes out, web_find.may_go asks first`

`shared.py`, in `SEEN_BY`: `**dict.fromkeys("web_search web_read web_collect research".split(), THREAD),  # they carry their owner`

`signin.py`: add `"/crew/web"` to `PARTS`.

`app.html`: the style `<link rel="stylesheet" href="/co-web.css" />` after co-vault.css, the script `<script src="/co-web.js"></script>` after co-docs.js, and before the link to Jobs:

```html
<a href="#/web" data-page="web" class="rail__extra" hidden><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5a7.5 7.5 0 1 0 0 15 7.5 7.5 0 0 0 0-15M4.5 12h15M12 4.5c2.4 2.2 3.4 4.7 3.4 7.5s-1 5.3-3.4 7.5c-2.4-2.2-3.4-4.7-3.4-7.5s1-5.3 3.4-7.5" /></svg><span>Online</span></a>
```

`shell.js`: nothing. `co-web.js` brings its own icons and its part of Home.

Small ones: `helper_kinds.py` `"web": ("Search and read the internet", ("web_search", "web_read", "web_collect", "research", "web_fetch"))`; `helper_chat.py` `"web_search": ("Searched the internet", False), "web_read": ("Read a web page", True), "web_collect": ("Collected a table from a website", True),
"research": ("Researched a question", True)`; `co-find.js` `["web", "Online"]` in `PAGES`; `trail.ENGINES` `"web": "the internet"`; `care.DATABASES`
`"web.db": "What was looked up online, and the pages behind each claim"`.

Afterwards run `python -m CortexOS.crew.care_docs`. `tests/test_crew_company_app.py::test_helpers_get_the_tools_and_the_gate_knows_every_one` wants every tool offered: set `CREW_SEARCH_URL` in it, since search is
offered only with a service. `tests/test_crew_web_joined.py` runs by itself once the lines are in. All of this was tried in a copy: joined tests 4 of 4, and the only other failures were that test, the guide not yet made again, and one timing test
(20,000 things in 0.1 s, 0.111 here with the computer busy; it passes alone).

## A price for another time

When the question asks for a month, a year or a week and a page gives a price for a day, `web_check.over_time` makes the sum: "RM5 x 30 days = RM150 a month".
It reads the price and its time out of the page's own words, one right behind the other, and shows the sum beside the claim as our own. The model makes no sums:
one that it writes holds a figure that is on no page, so it is refused, right or wrong. An amount made larger with a word ("RM5 billion") or put into another dollar is refused too.
Two websites can belong to one company. The page cannot tell, so the count says sites.
