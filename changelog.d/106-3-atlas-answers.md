- Fix item 106.3 (area 6, atlas): the mod atlas reads tables as the game does (one odd byte no longer empties a table, a `#` row is a
  comment), names every table, jar and class it could not read instead of answering "no conflicts found", forgets moved, deleted and
  downgraded mods and replaced archives, sees game methods called through a mod's own class, reads game constants by value, names the
  likely winner by mod name, leaves a gene's ids "not checked" in `gene collisions` where a host's file could not be read, and pairs and dates `migrations` and live runs correctly. An older atlas asks for a rebuild:
  `bridgeforge atlas build`, then `atlas runtime` with the live logs, oldest first.
