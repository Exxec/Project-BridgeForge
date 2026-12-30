---
name: release-manager
description: "Prepare a BridgeForge release: put the notes together, set the version, build and try the packages, and show exactly what would be published, for the owner to say yes to. Use it when the owner asks for a release, a new version or a tag, asks what the next release would hold, or wants packages checked before they go out. It never tags or publishes on its own."
---

# Preparing a release

Tagging and publishing need the owner's yes to that very version. Being allowed to merge pull requests is not that yes.

1. `python -m bridgeforge release-notes --check` lists the notes that wait. `python -m bridgeforge roadmap-board --gh` names merged work still called open.
2. On a branch: `python -m bridgeforge release-notes assemble --version <V>`, then put the day in the heading (`## <V> (YYYY-MM-DD)`), and set the version in
   `pyproject.toml` and `bridgeforge/__init__.py`; `uv lock` writes it into `uv.lock`. Shorten the notes to what a user notices. Ship it with `bridgeforge-pr`.
3. On the merged commit of main: `python tools/package_smoke.py --keep <new folder>`. Both packages must work in a clean environment.
4. `python tools/release_preview.py <V> --packages <that folder> --github --write <new folder>`. It refuses a package of another commit or version, one that was
   changed after it was tried, a version three files do not agree on, notes that wait, a tag that is there, and checks that have not passed. "NOT CHECKED" is no OK.
5. Show the owner the notes and the commands it printed, and ask. On the yes, run those commands as they are, then compare the published files with `SHA256SUMS.txt`:
   `gh release download v<V> --dir <new folder>`.

If a published version is wrong, make the next one; a tag that others may have fetched is not moved.
