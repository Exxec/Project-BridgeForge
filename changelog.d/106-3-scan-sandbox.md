- The scan now uses the game's own rule for the classes mod code may not use, and only the jars the game loads (item 106.3).
  StringWriter, ByteArrayOutputStream, FileNotFoundException and the rest of `java.io` the game refuses are reported, and
  FileReader, `Path`, `Paths` and InvocationTargetException no longer are, in the scan, `rebuild-jar`, `patch-jar-class` and
  `delegate-method`. Every script under `data/` and every jar source folder is read, wildcard imports included. A bundled library
  no mod code reaches is an information line (`sandbox-forbidden-in-unused-library`). A jar mod_info.json does not list is
  `jar-not-listed` and no longer hides a loose script. A `--vanilla-core` that is not a starsector-core folder is refused, and the
  report says when no core was used. One damaged class no longer hides the rest of its jar or ends the scan; a class that cannot be
  read is `jar-class-not-parsed`; a Janino run that did not finish is `loose-script-janino-not-run`. A stored scan goes stale when
  the port record, the settings baseline, the JDK or the other mods' classes change. `bridgeforge-state/reference-installs.json`
  (`{"folder": "..."}`) says where the older game installs are.
