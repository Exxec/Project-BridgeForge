- Hull mods whose Codex page is an error line (ROADMAP-3 104.74). The Codex asks a hull mod for its text without a ship (RC8-110). Probe 0.3.21 fills
  that whole page for every hull mod of the mods under test and names the step that fails. `patch-jar-class` names the methods whose code a
  rebuild changes and the texts it loses or adds, and refuses a source that would put untranslated text back into a translated jar
  (`--allow-untranslated path/Class` when that is intended). `campaign-memory-live-object` no longer reports an intel, event or fleet group stored
  the way the game stores its own (one that keeps parts of the screen still is), and `hullmod-instance-state` no longer reports a field that nothing but its own uncalled getter
  reads.
