---
name: suite-tools
description: "Which sister project's check answers a question, how to run it, and what its answer does not prove. Use it when a mod or the game got slower or a change must stay within a frame-time budget (SPW), when a translated mod has a new version or a translation looks broken or inconsistent (Project Go), when a save must move to another build or mod list (Salvor), when a sprite was repainted or replaced (SpriteForge), or when a game build or a library changed and somebody asks what breaks (api-diff, library-builds, library-users)."
---

# The right check for the question

Run each from its own project's checkout at its main branch. All are offline but the played runs. Exit 0 is the only pass; 3, UNKNOWN, NO_DATA, INCONCLUSIVE and NOT CHECKED mean nobody knows.

## Slower, or within its budget? (SPW)

1. Three or more runs of one scenario before the change and three after; only the change differs. A run is one sample, however many frames it has.
2. Each run: `bridgeforge measured-run RIG/logs/TESTID.stdout.log --write R1.json`, or from a capture `spw measured-run CAPTURE --run-id R1 --scenario S.json --output R1.json`.
3. A person writes `budget.json`; then `spw budget budget.json --before B1.json B2.json B3.json --after A1.json A2.json A3.json --changed mods.MODID`.

The game holds 60 frames a second: below 16.7 ms nothing shows, so a light scenario proves nothing (11 of 14 real runs, 2026-12-30). INCONCLUSIVE asks for more runs, not for another reading.

## A translation after an update (Project Go)

```text
ssmt-cli check-translations PROJECT... --report CHECK.json --previous OLD_PROJECT --glossary GLOSSARY.json --exceptions EXCEPTIONS.json
```

- Mend stale and lost translations and broken placeholders first: those reach the player. Terms and lengths are for a person's eye. An exception needs a reason and covers one text.
- Texts that did not change keep their translation. Whether a long line is really cut off shows only in the game.

## A save to another build (Salvor)

`python -m salvor rehearse CASES --work NEW` on a case made from a **copy**; the player's own save is never written. For a new case, look at every line of the first refusal before it goes into `expect`.
It is static: that the game loads, saves and reloads the result needs a rig run. A case holds a save and never goes into git.

## A repainted sprite (SpriteForge)

`python -m spriteforge respray WORK SPRITE` compares size, outline, mounts and edges with the sprite it replaces. Read that project's own `spriteforge` skill before anything else in that project. A WARN about too little detail is not a pass, and `game_ready` stays false until the sprite was seen in the game.

## What does a new build or library break? (BridgeForge)

- A game build against the archive: the `bridgeforge-catalogue` skill.
- A library against the builds: `bridgeforge library-builds LIBRARY`; with `--users LIBRARY_USERS.json` also the mods that take it.
- Two versions of a library: `bridgeforge library-users LIBRARY --against NEW --write DIR` names what was removed and who uses it. It also writes the file `--users` wants.

OK is about names and signatures, not about what a method does now: that needs a live run.

## Before a change is called finished

`bridgeforge contract-check` when a format two projects share was touched, and `bridgeforge suite-graph` for who reads what. Findings go to the owning project's roadmap, with BridgeForge's item id.
