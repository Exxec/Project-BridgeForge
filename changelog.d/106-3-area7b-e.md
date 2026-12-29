- ROADMAP-3 106.3, area 7, second part (report 7C, C1 to C15). An archive's jars are proven by content, not by name: each recorded jar install is kept with its
  SHA-256, and an older patch record is compared with the jar it kept and says "NOT PROVEN BY CONTENT" where that does not settle it. `state-snapshot` takes the
  data folder by default, refuses to mix two data folders in one snapshot (`--new-root`), and records what it could not open and how many files it took;
  `snapshot-restore-check` fails on a missing file and answers RESTORED_INCOMPLETE for folders the snapshot never saw. `build-tag` never touches `original/` and never
  loses an earlier manifest (`--replace-manifest`). `vendor-copy` names shared sounds and styles still to be copied and writes all or nothing; `translate-export` never
  drops a filled translation. `merge-plan`, `suite-health`, `contract-check` and `agent-diff-check` no longer pass what they did not look at, and `relink`,
  `port-interfaces`, `patch-jar-sources`, `validate`, `compile`, `archive-preflight` and `archive` no longer exit 0 after a refusal.
  After the second review: `build-tag` searches only `working/` when there is one; `state-snapshot` also refuses a data folder that lost `In operation/`,
  `bridgeforge-state/` or everything in `Done/`; `archive` and `record --archive` name each jar not proven by content; `vendor-copy KIND ID` names shared entries,
  writes all or nothing, and refuses a plan that leaves the mod or a table with an open quote; `test-plan` warns about a manifest of another folder and reads a kept
  one (`--since r0.earlier-1`); `merge-plan` keeps two runs of one workflow apart.
