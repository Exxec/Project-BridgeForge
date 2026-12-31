- A folder Windows has locked no longer ends `target-impact`, `dependency-graph` or `check-impact` for the whole queue: it is named, counted as
  not read, and the rest goes on. `target-impact` calls a mod UNREADABLE, not CLEAN, when some of its files could not be read (106.3).
  A scan refuses a mod with a folder it cannot list: with `data/` locked it had no findings.
