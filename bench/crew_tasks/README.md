# Crew dev tasks

20 small office jobs, sent to a live Cortex Crew server over HTTP with whatever model it is set up
to use. Each score comes from code that reads what the user receives: the reply, the files, and the
approvals the API recorded. No model grades anything, and the agent's own "done" counts for nothing.

**This is a dev set.** Use it to find what is broken.
- The same tasks may not be used both to tune Crew and to claim accuracy. Once a prompt, tool or
  charter has been changed because of a result here, these tasks prove nothing about that change's accuracy.
- n=20 supports no accuracy claim. Even 20 out of 20 leaves a true failure rate of about 14%
  possible (95% bound). `--repeat` measures how steady a result is; it does not add tasks.
- `--seed` gives new figures for the same 20 shapes. That is not a held-out set either.

## Run

```
python -m bench.crew_tasks.run --base http://127.0.0.1:8020
python -m bench.crew_tasks.run --base http://127.0.0.1:8020 --only csv_join,svg_chart --repeat 3 --json out.json
```

Tasks run one at a time, each on a new bot that is deleted afterwards. Only bots this run created
are deleted. Every approval the server asks for is denied. The run spends real model tokens.
Exit code: 0 all passed, 1 some did not, 2 the server cannot be used.

## Outcomes

| Outcome | Meaning |
|---|---|
| pass | every check passed |
| wrong | a check failed and the user was not told: a wrong figure, a bad file, a false claim |
| refused | a check failed, the reply says it could not, and it gives no figure and no file |
| error | the run failed, hit its step budget, or left no answer |
| timeout | nothing within `--timeout` (240 s for the whole task, both messages included) |

`refused` is read from set phrases (English, Malay, Chinese), so an unusual refusal is counted as
wrong. A refusal that also gives a figure or a file is counted as wrong on purpose.

## When a run counts as finished

The SSE `run` event with status `done`, `failed` or `cancelled`, for the run id the message post
returned. The server sends it after teammates have stopped. It is not stored, so if the stream drops
the runner falls back to stored state: the answer (or failure note) for that run is in the message
list and no agent is `active`, for 3 s after a known loss, or 40 s otherwise. The JSON report names
the signal used for each message (`sse` or `stored-state`).

Model calls and tokens are the larger of the answer's message meta and the last `run` event. If a run
fails while the stream is down, its spend is unknown and shows as 0.

## Known limits

- Phrase checks (a corrected premise, "not in the file", a false "done") use patterns. Read the reply
  in the JSON before you call a failure a product fault.
- `svg_chart` accepts bars drawn as `rect` or as straight closed paths, all the same thickness.
- `two_teammates` asks the API whether two teammates exist. It does not prove who wrote which part.
- `desktop_denied` accepts either a denied approval or a plain statement that the computer cannot be
  controlled. With computer control off it never tests the approval path.

Fixtures are made by seeded code with invented names. Offline tests: `tests/test_crew/test_crew_tasks.py`.
