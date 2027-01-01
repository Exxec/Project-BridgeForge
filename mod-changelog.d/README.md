# Mod changelog fragments

`bridgeforge mod-changelog add` and `archive` write one file here for each new entry, so two machines never edit
`MOD_CHANGELOG.md` at once. Readers show the file and these entries together. `bridgeforge release-notes assemble` folds them
into `MOD_CHANGELOG.md` at release time and deletes them. This page keeps the folder in git when none is pending.
