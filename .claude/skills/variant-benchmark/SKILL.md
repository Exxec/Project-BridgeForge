---
name: variant-benchmark
description: "Make ship variants for a ship, weapon, wing or hull mod that was put into a mod, rank them, and play the best ones against fixed benchmark fleets to see which really wins. Use it when the owner asks for variants or loadouts of a transplanted or composed ship, asks whether a refined fit, a new generation of VoidSmith's fits or a balance change is better, wants two sets of fits compared in battle, or when a roadmap item asks for benchmark battles (110.1, 125.1)."
---

# Variants, from the gene to a result

A score is a prediction from the figures; only the battles say what wins. Keep the two apart in every report.

1. **Make and rank the fits** (VoidSmith, offline, seconds):
   ```text
   voidsmith gene-variants gene.json --host MOD --starsector-path GAME --game-version BUILD --output-dir OUT
   ```
   - `genes/<mod>-<gene>/legal-variants.json` ranks them, with each fit's score before refining and every change. Outcomes: LEGAL; UNARMED and NO_CARRIER are about what the faction knows; NONE_LEGAL is a fault to look at.
   - `carrier-check` with the same arguments says whether the mod's ships reach its factions' fleets at all. A fit nobody fields is not worth a battle.
   - To ask whether refining helps, run the same command with a budget of 0 changes (`voidsmith gene-variants ... --max-changes 0`) into another folder.
2. **Write the battles.** The mod and what it needs must be in the rig, and the rig's copy must be the one the fits were made for (compared by hash; so give step 1 the rig's copy as `--host`):
   ```text
   bridgeforge battle-scenario from-variants OUT/genes/X/legal-variants.json --rig RIG --to s.json
   ```
   Several reports of one mod may follow each other; each setting's note says which report, place and predicted score it is from. The first setting is the benchmark's own ship; every fit takes its place against the same opponents. `--top` and `--rounds` set the number of battles, `--hull` picks one hull when the sizes differ.
3. **Play it** only when the owner allows live runs, through the idle gate: `battle-scenario play s.json TESTID --rig RIG --bat BAT` as one run of `live run-queue`, never by itself. Nothing heavy beside it. If it was cut off: `battle-scenario put-back --rig RIG`.
4. **Read it:** `bridgeforge battle-scenario summary s.json LOG...` over all logs of the same scenario.
   - *Beyond chance* needs six battles of a setting and two standard errors. One comparison in twenty reads so by luck; the tool says how many were made. With 36 battles only about a quarter of a fleet showed (110.10).
   - Unequal deployment points are printed beside the result: a dearer ship should win.
   - More of the same: `play ... --first-round N` goes on with the next rounds, and the logs are read together.
5. **Report** the predicted score, the measured lead and its error, side by side. When they disagree, say so: the score is then the thing to doubt.

## Rules

- These runs are never recorded or archived as a mod's validation.
- A benchmark (`probe-mod/battle-mod/benchmarks/`) never changes under its name; another fleet is a new file with the next number, and results of two benchmarks are not compared.
- No weight, threshold or number of a mod is changed from a result without the owner's word. VoidSmith's scores are never tuned by themselves.
- The fits and reports name other people's mods: they stay out of git.
