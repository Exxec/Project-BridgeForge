- `scan` reads a mod's tables the way the game does (ROADMAP-3 106.3, review area 3). A row that starts with `#` no longer counts as
  a defined hull mod, weapon or wing, and one byte that is not UTF-8 no longer switches off every check on its file. New findings for
  faults the game stops for at start-up: `csv-duplicate-key`, `csv-row-without-key`, `csv-quote-left-open`,
  `csv-required-number-missing`, `ship-system-without-row` and `weapon-projectile-undefined`. A `.ship`, `.skin`, `.variant`, `.wpn`,
  `.proj` or `.system` that does not parse is reported too.
