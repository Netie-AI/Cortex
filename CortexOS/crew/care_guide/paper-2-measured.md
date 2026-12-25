## What was measured

All of this is from 2026-12-22. The samples are small. They show what happened in these runs, not how often it will be right for another
company.

| What | Result | On what | Repeat it |
|---|---|---|---|
| A company it had not loaded before, from files to checked answers | 27 of 27 checks right, on two runs | One invented company with known mistakes and known answers. It is a development set: the program was improved against it | `python -m bench.new_company.make DIR`, then `python bench/new_company/run.py --base CREW --dms DMS --dir DIR`. Needs a running Crew, DMS and a model |
| Tables in PDF files | Precision 0.949, recall 0.874, counted in cells | 7 invented documents with layouts that were not used for tuning. One of the 7 gave no table | `python -m bench.pdf_tables.score heldout`. Needs nothing else |
| One look at a Windows screen | 6 ms, and about 144 tokens against about 1,049 for a full screen picture. The tokens are an estimate | The `windows-latest` machine of GitHub Actions | The hands tests in the Pointer repository. They are not in this one |
| Typing on a real laptop | Notepad: 37 of 37 characters right, after three fixes. Calculator: 1234.5 x 6 = 7,407 | One laptop, one text, one sum | By hand on a Windows laptop. There is no script for it here |
| First real company | Every figure shown was the same as a count by hand | Netie itself: 1,311 pull requests and 621 issues | `python scripts/netie_first_client.py --owner NAME --out DIR`, load the files, count by hand. The data is private |

Checked by tests that run without a model or a network, in `tests/test_crew_care.py`:

- Marked secrets were put into the company record, the files brought in, chats, helper notes, workspace files, settings, saved keys, error
  messages, log lines, class and file names, and a path with a user name. None came out of any support tool or of the Care page.
- An order hidden in an error did not reach the engineer's assistant by any of the ways that were tried.
- The code of one door did not open the other, and a code that was ended stopped a session that was open and a call that was running.
- A proposal with a patch changed no file, not even after a yes.

Repeat them with `python -m pytest tests/test_crew_care.py -q`.

## What is not proven

- How often answers are right for a company we have not seen. Two runs on one invented company cannot say it.
- How PDF tables from real companies come out. The documents in the test are invented, and 7 is few.
- Scanned papers and handwriting.
- That a figure that was worked out for one company is right for the next. Compare with the company's own papers first.
- Desktop control beyond the two programs named above.
- How much time a company saves. It was not measured, so no number is given.
- Many people at once, a very large company, and months without a restart.
- That the support door can never give out customer data. The tests cover the places we could think of. A new store or tool needs a new
  secret planted in the test.
- That a person who can change files on the computer cannot hide it. The activity list refuses changes through the program only.
- An outside security review, or any certificate. There is none.
- Installing from the image. The guide says how, but it was not run when it was written.
