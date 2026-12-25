# Find a fault

1. Open **Care**, or run `care health`. Do what the line that is not ok says. Most faults end here.
2. Look at the faults:

       CREW_DATA_DIR=<the data folder> .venv/bin/python -m CortexOS.crew.care faults

   | Field | Meaning |
   |---|---|
   | type | The kind of error, and a fixed reason code such as `(ENOSPC)` or `(SQLITE_BUSY)` when there is one |
   | place | File, line and function in our code where it started |
   | count, first_at, last_at | How often, and since when. Compare with the time of the last update |
   | version | The version that had it last. An old version means that it may be mended already |
   | route | The pattern of the page address, never the address that was asked for |
   | trace | The way through the program, without any words |

3. Open the place in the same version of the code: `git show <commit>:<file>`.
4. The words of the error are not kept, because they can hold a customer's name. When you must have them, read the log on the
   computer itself, with the owner's permission: `journalctl -u cortex-crew --since today`, or `Crew.log.err` on the laptop.
   Do not paste that log into an AI program.
5. Write a test that shows the fault with made-up data. Mend it. Send it through the normal review. It reaches the company with
   the next update.

| What people say | Look at first |
|---|---|
| The page says that Crew did not answer | Is the program running, and is the disk full |
| "This is not a name Netie answers to" (421) | `CREW_HOSTS`, in the topic server |
| Helpers do not answer | AI model in Care, then one message to a helper |
| Numbers say that no company data is loaded | Business data in Care, then `CREW_DMS_URL` |
| Slides cannot be made | Slides in Care, then `CREW_DECK_URL` |
| This Crew already belongs to a company | Not a fault. See the topic one-copy |
| Desktop control does nothing | Cortex in Care, then Pointer, then the yes that is waiting on the page |
