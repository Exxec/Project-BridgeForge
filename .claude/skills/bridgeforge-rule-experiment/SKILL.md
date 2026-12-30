---
name: bridgeforge-rule-experiment
description: "Settle whether a BridgeForge fixer or check is needed, by evidence, the way ROADMAP-3 item 99 requires. Covers javap of the target core first, then (only if javap cannot settle it) one rig-only scratch-mod boot on the 0.98.5a rig: building the scratch mods and a logging plugin with the core's own javac, installing them with a backup, the idle gate and one direct smoke boot, reading the prefixed result lines, restoring the rig, and recording an RC8-NN row. Use it whenever the owner or the roadmap asks whether a standing rule, fixer, approval or finding is \"really needed\", to \"reassess\", \"prove\" or \"test\" a rule, or for any 99.x experiment."
---

# Settling a rule by evidence (item 99)

The owner's rule (2026-11-27): a fixer runs without asking only when an RC8-NN row in `docs/RC8_BEHAVIOUR.md` (a live run, a
log or javap) shows the game fails without its change. Compiling is not proof of behaviour, and the scanner's own
explanation is not evidence. Rows RC8-56 to RC8-64 were made this way; RC8-63/64 (2026-12-07) are the model.

## 1. Say what the rule assumes

Read the check (`git grep` the finding id under `bridgeforge/`), its fixer (`bridgeforge/fixers/`), its tier
(`bridgeforge/automation_tiers.json`), and its history (ROADMAP-3, `docs/archive/`). Write the assumption as one testable
sentence: "the launcher unticks a mod whose base version differs" (RC8-64 showed only a different *major* does).

## 2. Try javap first

Often the core's bytecode answers it without a run. Use the target core's own JDK (`<core>\..\jre\bin\javap.exe`):

```
javap -classpath "<core>\starfarer_obf.jar;<core>\starfarer.api.jar" -c -p com.fs.starfarer.<Class>
```

- Obfuscated classes keep their package; `jar tf starfarer_obf.jar` and a byte grep for a string constant (an error message,
  a file name) find them. Record class and method names in the row: they change between builds.
- Settled by javap means the code path is unambiguous (for example `VersionInfo.getCompatLevel`). If it depends on data,
  threading or what a caller does, run it (RC8-63: bytecode said descriptions would show U+FFFD; live they were normalised).
- Several findings at once: brief one read-only agent per finding or pair, in parallel, each writing raw javap output to the
  scratchpad and returning SETTLED-BY-JAVAP / NEEDS-LIVE / NEEDS-OWNER with an experiment design.

## 3. Build the scratch mods (only when a run is needed)

Put every case into one boot. Folders are named `zz-bf-*`, ids `bf_*`, `"description"` says "Rig-only experiment (ROADMAP-3
99.x). Never shipped." Keep the build script and sources in the scratchpad, then copy them to
`bridgeforge-state/exp-<item>-<date>/` on the machine that runs it.

- **A plugin that logs, not one that asserts:** a `BaseModPlugin` whose `onApplicationLoad` tries each case in its own
  try/catch and logs `PREFIX <case> <result>` with `Global.getLogger`, then `PREFIX DONE`. Log code points as `<U+XXXX>`
  when text is involved, so the log's own encoding cannot blur the result.
- **No reflection, even in a jar:** the game's sandbox throws `SecurityException: File access and reflection are not
  allowed to scripts` for `java.lang.reflect.Method` (BF993-0985a-20261208). `Class.forName` and `newInstance` work; call
  methods directly, through an interface, or as a method reference.
- **Calls linked against an older API:** compile that one class against the older core's `starfarer.api.jar`, and the
  rest against the target's. For a class implementing an interface as an old mod did, compile against a stub copy of the
  old interface kept out of the jar (`99.3` BF993 build in `bridgeforge-state/exp-99-3-20261208/`).
- **Compile with the core's javac** (Java 17), never another JDK, and with `-proc:none`:
  ```
  <core>\..\jre\bin\javac --release 17 -proc:none -cp "<core>\starfarer.api.jar;<core>\log4j-1.2.9.jar;<core>\json.jar" -d classes src\...
  <core>\..\jre\bin\jar cf zz-bf-x\jars\bf_x.jar -C classes .
  ```
  Only the JDK `jar` tool: a jar written another way loaded no class at all (CLAUDE.md).
- A loose script (`data/scripts/...java`) is compiled by the game's Janino, which rejects lambdas and generic calls; test
  a Janino case as a loose script on purpose, everything else from the jar.
- A Fatal (a missing weapon, a broken JSON) ends the boot before the plugin runs: give each Fatal-risk case its own boot,
  or prove it from the log of the first one.

## 4. Run it on the rig: one gated boot

On Test1 (this machine's console session, or over SSH with the `test1-run` skill), from the checkout that holds the rig:

```
python .claude/skills/bridgeforge-rule-experiment/scripts/scratch_mods.py install "In operation/_rig-0985a" <built dir>
bash .claude/skills/bridgeforge-rule-experiment/scripts/gate_smoke.sh "<repo>" "In operation/_rig-0985a" <RUN-ID> <idle-check.cmd>
python .claude/skills/bridgeforge-rule-experiment/scripts/read_results.py "In operation/_rig-0985a" <RUN-ID> <PREFIX>
python .claude/skills/bridgeforge-rule-experiment/scripts/scratch_mods.py restore "In operation/_rig-0985a"
```

- **Owner rules for every run:** `bridgeforge live status` must not be PAUSED; ten idle minutes on Test1's desktop and no
  java (the gate checks both, with the `live-run` skill's `idle-check.cmd`); FR + Prepatcher (`run-j25-frpp.bat`); nothing
  else on Test1 during the run. Run the gate in the background and read its lines.
- **`--direct`:** the harness's launcher Play click does not get past the Fast Rendering launcher (99.4). A launcher start
  still writes "Saving enabled mod list [...]" before it stalls, which is the evidence for launcher questions.
- **Run id:** `<NAME>-0985a-<yyyymmdd>`; a second attempt gets a new letter (`DATAFMT2B`), never the same id.
- **A failed run is diagnosed, never re-run blind** (the `bridgeforge-live-triage` skill). `read_results.py` exits 1 with
  the reason when the plugin never ran or stopped part way.
- **Always restore,** even after a failure, and check with `scratch_mods.py status`: no backup pending, no `zz-bf-*`.
  `install` refuses to run over an unrestored experiment or to overwrite a folder already in the rig, and `restore`
  removes only the folders `install` recorded: Test1's rig keeps older experiments' scratch mods, disabled.
- Experiments are never recorded or archived (`probe-group record` is for revived mods).

## 5. Record it

- One row per fact in `docs/RC8_BEHAVIOUR.md`: what the game does, the evidence (run id, the log line, javap classes and
  the date), and the consequence for the finding ("needed", "needed only when ...", "a label"). Insert it in number order.
- The 99.3 entry in `ROADMAP-3.md`: move the finding from "evidence does not settle it" to proven needed or unneeded, citing
  the row. When the evidence splits the case, put the choice to the owner with a **For the owner:** question and a
  recommendation; change the code only after the ruling (99.3's gameVersion change, PR #276, is the pattern).
- A changelog fragment, then the `bridgeforge-pr` skill. Docs-only PRs run CI's short path.
