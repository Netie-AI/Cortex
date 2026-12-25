# One copy for each company

Each company gets its own copy of Crew, with its own data folder, its own port and its own key. A copy that has loaded one
company refuses a second one.

Why: one running program always has something that is shared. A separate checker tried two companies in one copy and kept finding
such things: search results, waiting approvals, the helpers' notes, pages that were still open. Each could be mended, but nobody can
prove that none is left. Two programs with two folders have nothing to share.

For a second company on the same server:

1. A second data folder, for example `/srv/netie/second`.
2. A second port, for example 8022.
3. A second user on the server, so that one copy cannot read the folder of the other.
4. A second space in DMS, made by its own Set up.

`CREW_MANY_COMPANIES=1` lifts the rule. It is for the maker's own made-up test companies. Never set it where real customers' data
is held. The program and its updates are the same for everyone, so a mended fault reaches every company with the next update.
