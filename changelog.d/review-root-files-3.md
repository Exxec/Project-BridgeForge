- An independent review of eleven more root files found 13 faults, all fixed (106.3). `battle-scenario play` no longer ends in an error after its last
  battle; `probe-group duel` writes nothing into a rig it may not use and takes its mod out of the list again; a stalled battle is given up also
  when no evidence could be taken, and one that goes on is not. `scenario check` answers NOT_CHECKED (exit 3) when nothing was looked at.
  `library-builds --users` needs a `LIBRARY_USERS.json` made from today on: a mod changed since is NOT CHECKED. The dossier counts what factions
  of the present format know, and repeated log lines are counted once.
