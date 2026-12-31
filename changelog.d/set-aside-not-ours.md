- `requalify` judges a new game build by our own archives only and names the other mods it finds in `Done/`; the new `set-aside` moves those to
  `Done/_not-ours/`, which no command walks (owner 2026-12-31; nothing is deleted, `--back NAME` undoes one, and the gene bank still finds its sources there).
  `corpus-index build` opens a zip on the disk instead of reading it whole into memory, no longer waits for the disk after every file, and looks for newly readable file types in one pass.
