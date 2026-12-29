- The scan's second review (item 106.3). Spec files are read from the folders the game lists and no others (RC8-100), the mods a
  dependency itself needs count as present, and `generators.csv` and the `ai` of abilities.csv are among the classes checked. The scan sees an old game method an abstract class
  passes on to its subclasses; the `buttonPressed` fixer no longer replaces an inherited handler; `patch-jar-class` and `rebuild-jar`
  judge only the refused classes a rebuild adds; `jar-audit` uses the game's own rule; a leading slash in mod_info's `jars` is read as
  the game reads it. The probe looks up the ships of missions that are only in a jar.
