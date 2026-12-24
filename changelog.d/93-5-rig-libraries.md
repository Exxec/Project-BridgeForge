- `probe-group install` and `rig-up` take `--libs-from MODS_FOLDER`: a library the mods need and the rig lacks is found by id,
  with what it needs in turn, and copied from there. The highest version is taken when the folder holds several, and a library
  whose `gameVersion` predates the game build is flagged. Without the option a missing library now stops the command before the
  rig is changed. `probe-group plan` also takes the higher of two copies in one source (ROADMAP-3 93.5).
