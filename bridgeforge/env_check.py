"""`env-check`: read a launcher bat and its vmparams / @argfiles and report what the launch really loads (ROADMAP item 63).

Why: the AoTD Toolbox Scheduler Fork needs the StarsectorPrepatcher javaagent, which must be the last `-javaagent`.
An earlier plan said the owner's launch had no agent because only `Miko_Rouge.bat` was read and not the `@Miko_Simple.txt`
argument file it passes to java (docs/AOTD_COMPAT_PLAN.md, correction 2026-10-10). This command follows `@argfiles`.

Read-only. Reports java version, javaagents in order, whether Prepatcher is last, heap, and which enabled mods need
Prepatcher while the launch lacks it.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable

from bridgeforge.bytecode.java_matrix import PREPATCHER_MARKER, _major
from bridgeforge.launcher_text import RIG_VARS, argfile_words, expanded_lines, is_opaque, is_script_argument, set_somewhere, tokens as line_tokens

PREPATCHER_VALIDATED_MAJORS = (17, 27)  # StarsectorPrepatcher 0.18.4 docs/COMPATIBILITY.md; Java 28 is owner-reported only
PREPATCHER_NEEDERS = frozenset({"starsector_prepatcher", "aotd_theory_of_toolbox"})
_RT_IS_BAT_DIR = re.compile(r'\s*@?SET\s+"?RT=%~dp0"?\s*', re.IGNORECASE)
_SETS_RT = re.compile(r'\bSET\s+(?:/[AP]\s+)?"?RT\s*=', re.IGNORECASE)
_COMMENT = re.compile(r"\s*@?(?:REM\b|::)", re.IGNORECASE)
NESTED = "@@"  # marks an @file named inside an argument file: read_launch leaves it unexpanded
_HEAP = re.compile(r"-Xmx(\d+)([kKmMgG]?)")


def without_comments(text: str) -> str:
    """A batch file's text without its REM and :: lines."""
    return "\n".join(line for line in text.splitlines() if not _COMMENT.match(line))


def _rt_is_bat_dir(java: str, text: str) -> bool:
    """RT is the launcher's folder when java starts: set before the java line, and by nothing but whole `SET RT=%~dp0` lines."""
    lines = without_comments(text).splitlines()
    sets = [index for index, line in enumerate(lines) if _SETS_RT.search(line)]
    uses = [index for index, line in enumerate(lines) if java in line]
    return bool(sets and uses) and sets[0] < uses[0] and all(_RT_IS_BAT_DIR.fullmatch(lines[index]) for index in sets)


def expand_java(java: str, bat: Path, text: str) -> str:
    """The launcher's java with a leading `%~dp0`, or `%RT%` where the launcher sets RT to it, as the absolute path it means
    (93.9). Any other variable stays: this process does not know what a batch file would put there."""
    variables = ["%~dp0"] + (["%RT%"] if _rt_is_bat_dir(java, text) else [])
    for variable in variables:
        if java.upper().startswith(variable.upper()):
            rest = java[len(variable):].replace("\\", "/").lstrip("/")
            return os.path.normpath(Path(bat).resolve().parent / rest)
    return java


def _in_bat_dir(name: str, folder: str) -> str:
    for var in RIG_VARS:
        name = name.replace(var, folder)
    return name


def _resolve(name: str, bat_dir: Path) -> Path | None:
    candidate = Path(_in_bat_dir(name, str(bat_dir) + "\\").replace("\\", "/"))
    options = [candidate] if candidate.is_absolute() else [bat_dir / candidate, bat_dir / "starsector-core" / candidate, bat_dir.parent / candidate]
    return next((p for p in options if p.is_file()), None)


def _argfile_tokens(path: Path, seen: set[Path], files: list[str]) -> list[str]:
    path = path.resolve()
    if path in seen:
        return []
    seen.add(path)
    files.append(str(path))
    # The JVM does not expand an @file named inside an argument file (JDK 25 takes it for the main class, 2026-12-29).
    return [NESTED + token if token.startswith("@") else token for token in argfile_words(path.read_text(encoding="utf-8", errors="replace"))]


def _expand(token: str, bat_dir: Path, seen: set[Path], files: list[str]) -> list[str]:
    if token.startswith("@") and len(token) > 1:
        target = _resolve(token[1:], bat_dir)
        return _argfile_tokens(target, seen, files) if target else [token]
    return [token]


def _java_home_info(java_token: str) -> tuple[int | None, str]:
    java = Path(java_token.replace("\\", "/"))
    home = java.parent.parent
    release = home / "release"
    if release.is_file():
        for line in release.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("JAVA_VERSION="):
                version = line.split("=", 1)[1].strip().strip('"')
                return _major(version), version
    major = _major(home.name)
    return major, home.name


NO_JAVA = ("launcher-java-missing", "java-command-not-found")  # the launcher starts nothing
_NOT_JAVA = ("REM", "ECHO", "::", "SET", "CD")  # commands whose words are not java's; what follows their `&&` is a command of its own


def read_launch(bat: Path, vmparams: list[Path] | None = None) -> dict:
    """Tokens of the java command line in `bat` with every @argfile and extra vmparams file expanded in place."""
    bat = Path(bat).expanduser().resolve()  # a relative launcher path left %RT% argument files unresolved (found 2026-10-12)
    bat_dir = bat.parent
    seen: set[Path] = set()
    files: list[str] = []
    java_token = ""
    tokens: list[str] = []
    text = bat.read_text(encoding="utf-8", errors="replace")
    lines = expanded_lines(text)
    variables: dict[str, str] = {}
    started = 0
    for number, (line, known) in enumerate(lines):
        words = line_tokens(line.strip().lstrip("@"))  # a leading @ only keeps cmd from echoing the line
        while words and words[0].upper().startswith(_NOT_JAVA):
            words = words[words.index("&&") + 1:] if "&&" in words and not words[0].upper().startswith(("REM", "::")) else []
        for index, word in enumerate(words):
            if word.lower().endswith("java.exe") or word.lower().endswith("\\java") or word.lower() == "java":
                if not java_token:
                    java_token, variables, started = word, known, number
                words = words[index + 1:]
                break
        else:
            if not java_token:
                continue
        for word in words:
            tokens.extend([] if is_script_argument(word) else _expand(word, bat_dir, seen, files))
    for extra in vmparams or []:
        tokens.extend(_argfile_tokens(Path(extra), seen, files))
    java = expand_java(java_token, bat, "\n".join(line for line, _known in lines))
    if java:
        tokens = _with_environment(tokens, java, "\n".join(line for line, _known in lines[:started]), variables, lambda word: _expand(word, bat_dir, seen, files))
    return {"java": java, "tokens": tokens, "files": files}


def _with_environment(tokens: list[str], java: str, before: str, variables: dict[str, str], expand: Callable[[str], list[str]]) -> list[str]:
    """The command line with the options the launcher sets in java's own variables, in the order the JVM takes them: JAVA_TOOL_OPTIONS,
    JDK_JAVA_OPTIONS (Java 9 on, @files too), the command line, _JAVA_OPTIONS. One set in a branch stays as `%NAME%`, not known."""
    def words(name: str) -> list[str]:
        if name in variables:
            return line_tokens(variables[name])
        return [f"%{name}%"] if set_somewhere(before, name) else []

    major = _java_home_info(java)[0]
    launcher = [] if major is not None and major < 9 else [token for word in words("JDK_JAVA_OPTIONS") for token in expand(word)]
    tokens = [*words("JAVA_TOOL_OPTIONS"), *launcher, *tokens]
    main_at = main_class_index(tokens)
    split = len(tokens) if main_at is None else main_at
    return [*tokens[:split], *words("_JAVA_OPTIONS"), *tokens[split:]]


def mods_needing_prepatcher(mods_dir: Path) -> tuple[list[dict], list[str]]:
    """(needers, what could not be read). Needers: enabled mods (from <mods_dir>/enabled_mods.json) that declare a dependency on
    Prepatcher or the Toolbox fork, or are the Toolbox fork itself. Files are read as leniently as the game reads them: strictly, 209
    of the 304 mods in `_rig-0985a` were passed over (106.3 D4)."""
    from bridgeforge.mod_files import read_mod_info
    from bridgeforge.scan.scanner import _load_lenient_json_file

    mods_dir = Path(mods_dir)
    if not mods_dir.is_dir():
        return [], [f"{mods_dir} is not a folder"]
    enabled_path = mods_dir / "enabled_mods.json"
    if not enabled_path.is_file():
        return [], [f"{mods_dir} holds no enabled_mods.json; is it the mods folder?"]
    listed = _load_lenient_json_file(enabled_path)
    ids = listed.get("enabledMods") if isinstance(listed, dict) else None
    if not isinstance(ids, list):
        return [], [f"{enabled_path} holds no list of mods that can be read"]
    enabled = {mod for mod in ids if isinstance(mod, str)}
    found, seen, unread = [], set(), []
    for folder in sorted(p for p in mods_dir.iterdir() if p.is_dir() and (p / "mod_info.json").is_file()):
        info = read_mod_info(folder)
        if info is None:
            unread.append(folder.name)
        if info is None or not isinstance(info.get("id"), str) or info["id"] not in enabled:
            continue
        seen.add(info["id"])
        declared = info.get("dependencies")
        deps = [d.get("id") for d in declared if isinstance(d, dict)] if isinstance(declared, list) else []
        needs = sorted(needed for needed in PREPATCHER_NEEDERS if needed in deps)
        if info["id"] == "aotd_theory_of_toolbox":
            needs = ["(is the Toolbox fork)"]
        if needs:
            found.append({"mod": info["id"], "needs": needs})
    missing = sorted(enabled - seen)
    if unread and missing:  # one of these folders may be one of these mods; without a missing mod nothing enabled went unread
        return found, [f"mod_info.json of {', '.join(unread)} cannot be read, and no folder was found for {', '.join(missing)}"]
    return found, []


def main_class_index(tokens: list[str]) -> int | None:
    """Index of the main class in an expanded java command line: the first token that is not an option, an option's value, an
    unresolved @argfile or a variable whose value is not known. Everything after it is an application argument, never a JVM option."""
    from bridgeforge.bytecode.java_matrix import VALUE_OPTIONS

    expect_value = False
    for index, token in enumerate(tokens):
        if expect_value:
            expect_value = False
        elif token.startswith("-"):
            expect_value = token in VALUE_OPTIONS
        elif not token.startswith("@") and not is_opaque(token):
            return index
    return None


def missing_argfiles(jvm_tokens: list[str]) -> list[str]:
    """The argument files the JVM options name that were not found: such a token stays in the expanded line."""
    return [token.removeprefix(NESTED).removeprefix("@") for token in jvm_tokens if token.startswith("@") and len(token) > 1]


def unread_variables(jvm_tokens: list[str]) -> list[str]:
    """Variables among the JVM options whose value the launcher does not say, an agent's path included."""
    return [token for token in jvm_tokens if is_opaque(token) or (token.startswith("-javaagent:") and "%" in _in_bat_dir(token, ""))]


def _finding(fid: str, classification: str, confidence: str, message: str) -> dict:
    return {"id": fid, "classification": classification, "confidence": confidence, "message": message}


def env_check(bat: Path, vmparams: list[Path] | None = None, mods_dir: Path | None = None) -> dict:
    launch = read_launch(bat, vmparams)
    tokens = launch["tokens"]
    main_at = main_class_index(tokens)
    jvm_tokens = tokens[:main_at] if main_at is not None else tokens  # after the main class are application arguments, not JVM options
    agents = [t.split(":", 1)[1] for t in jvm_tokens if t.startswith("-javaagent:")]
    prepatcher_at = [i for i, a in enumerate(agents) if PREPATCHER_MARKER in a]
    prepatcher_last = bool(prepatcher_at) and prepatcher_at[-1] == len(agents) - 1
    major, version = _java_home_info(launch["java"]) if launch["java"] else (None, "")
    heaps = [m for t in jvm_tokens if (m := _HEAP.fullmatch(t))]
    heap = f"{heaps[-1].group(1)}{heaps[-1].group(2) or ''}" if heaps else None
    needers, unread = mods_needing_prepatcher(mods_dir) if mods_dir else ([], [])
    findings = []
    argfiles = missing_argfiles(jvm_tokens)
    for name in argfiles:
        # Another launcher variable (%JDKARGS%) is not known here, so that file may well exist; every other name was looked for.
        known = "%" not in _in_bat_dir(name, "")
        if NESTED + "@" + name in jvm_tokens:
            findings.append(_finding("argfile-missing", "REVIEW", "HIGH", f"The argument file {name} is named inside another argument file, where java does not expand it."))
            continue
        findings.append(_finding("argfile-missing", "REVIEW" if known else "UNKNOWN", "HIGH" if known else "LOW",
                                 f"The argument file {name} {'was not found' if known else 'cannot be located: its name holds a variable'}, so its options (agents, heap, main class) were not read."))
    variables = unread_variables(jvm_tokens)
    for variable in variables:
        findings.append(_finding("launcher-variable-unread", "UNKNOWN", "LOW", f"The launcher passes {variable} to java and does not plainly set it, so the options in it (agents, heap) are not known."))
    for what in unread:
        findings.append(_finding("mod-list-unread", "UNKNOWN", "LOW", f"Whether an enabled mod needs Prepatcher is not known: {what}."))
    late = [t for t in (tokens[main_at + 1:] if main_at is not None else []) if t.startswith("-javaagent:")]
    if late:
        # `-javaagent:` after the main class is an application argument: the JVM never loads it (java-matrix --prepatcher appended the
        # Prepatcher agent after com.fs.starfarer.StarfarerLauncher in fr.vmparams, 2026-10-12, so the Toolbox fork saw no agent).
        findings.append(_finding("agent-after-main-class", "REVIEW", "HIGH", f"{len(late)} -javaagent option(s) come after the main class and are never loaded: {', '.join(late)}."))
    if prepatcher_at and not prepatcher_last:
        findings.append(_finding("prepatcher-not-last-agent", "REVIEW", "HIGH", f"Prepatcher is javaagent {prepatcher_at[-1] + 1} of {len(agents)}; it must be the last one."))
    if needers and not prepatcher_at:
        names = ", ".join(f"{n['mod']} ({'/'.join(n['needs'])})" for n in needers)
        findings.append(_finding("prepatcher-needed-but-missing", "REVIEW", "HIGH", f"Enabled mods need the Prepatcher javaagent but the launch has none{' in what could be read' if argfiles or variables else ''}: {names}."))
    if prepatcher_at and major is not None and major not in PREPATCHER_VALIDATED_MAJORS:
        findings.append(_finding("prepatcher-java-unvalidated", "REVIEW", "MEDIUM", f"Java {major} is outside Prepatcher's documented validated set {PREPATCHER_VALIDATED_MAJORS}; support is not claimed without separate validation."))
    if not launch["java"]:
        findings.append(_finding("java-command-not-found", "UNKNOWN", "LOW", "No java command line was found in the launcher; the version, agents and heap are unknown."))
    elif (program := Path(launch["java"].replace("\\", "/"))).is_absolute() and not program.is_file():  # a batch file's `\`, read on any system
        findings.append(_finding("launcher-java-missing", "REVIEW", "HIGH", f"The launcher starts {launch['java']}, which does not exist: the game will not start. A rig moved without the JDK folder beside it does this."))
    return {"schema_version": 1, "launcher": str(bat), "files_read": launch["files"], "java": launch["java"] or None, "java_major": major, "java_version": version or None,
            "javaagents": agents, "prepatcher_present": bool(prepatcher_at), "prepatcher_last": prepatcher_last, "heap": heap,
            "argfiles_missing": argfiles, "variables_unread": variables, "mods_needing_prepatcher": needers, "findings": findings}


def verify_rig_launchers(rig: Path, bats: list[str] | None = None) -> list[dict]:
    """Self-test of generated rig launchers (ROADMAP 70 H1.3): use the text, not just trust it. Per launcher: no -javaagent after the main
    class, the java it starts exists, every @argfile exists, a `-prep` launcher has the Prepatcher agent last and a plain one has none; across launchers: a `-prep`
    and a plain one never share an argument file (one shared fr.filtered.vmparams made every Fast Rendering launcher load the agent).
    Returns {"bat", "id", "message"} per problem."""
    rig = Path(rig).expanduser().resolve()
    names = bats if bats is not None else sorted(p.name for p in rig.glob("run-*.bat"))
    problems: list[dict] = []
    users: dict[str, dict[str, set[str]]] = {}
    for name in names:
        bat = rig / name
        if not bat.is_file():
            problems.append({"bat": name, "id": "launcher-missing", "message": f"{name} was not written"})
            continue
        result = env_check(bat)
        for finding in result["findings"]:
            if finding["id"] in ("agent-after-main-class", "prepatcher-not-last-agent", *NO_JAVA):
                problems.append({"bat": name, "id": finding["id"], "message": finding["message"]})
        launch = read_launch(bat)
        for argfile in result["argfiles_missing"]:
            problems.append({"bat": name, "id": "argfile-missing", "message": f"argument file {argfile} does not exist"})
        prep_expected = name.endswith(("-prep.bat", "-frpp.bat")) or "prepatcher" in name  # -frpp: Fast Rendering + Prepatcher (93.42)
        for variable in result["variables_unread"]:
            problems.append({"bat": name, "id": "launcher-variable-unread", "message": f"{variable} is not plainly set, so which agents the launcher loads is not known"})
        if prep_expected and not result["prepatcher_last"] and not result["variables_unread"]:
            problems.append({"bat": name, "id": "prep-launcher-without-agent", "message": "a -prep launcher must carry the Prepatcher agent, last"})
        if not prep_expected and result["prepatcher_present"] and "miko" not in name:
            problems.append({"bat": name, "id": "plain-launcher-with-agent", "message": "a launcher without -prep loads the Prepatcher agent"})
        for argfile in launch["files"]:
            users.setdefault(argfile, {"prep": set(), "plain": set()})["prep" if prep_expected else "plain"].add(name)
    for argfile, groups in sorted(users.items()):
        if groups["prep"] and groups["plain"]:
            problems.append({"bat": ", ".join(sorted(groups["prep"] | groups["plain"])), "id": "argfile-shared-between-variants",
                             "message": f"{Path(argfile).name} is used by both a -prep and a plain launcher"})
    return problems


def render(result: dict) -> str:
    lines = [f"Launcher: {result['launcher']}", f"Files read: {', '.join(result['files_read']) or 'none'}",
             f"Java: {result['java_version']} (major {result['java_major']})", f"Heap: {result['heap']}"]
    lines.append("Javaagents: " + (" -> ".join(Path(a.replace('\\', '/')).name for a in result["javaagents"]) or "none"))
    absent = "not known, an argument file or variable was not read" if result["argfiles_missing"] or result["variables_unread"] else "absent"
    lines.append(f"Prepatcher: {'present, last' if result['prepatcher_last'] else 'present, NOT last' if result['prepatcher_present'] else absent}")
    lines += [f"[{f['classification']}/{f['confidence']}] {f['id']}: {f['message']}" for f in result["findings"]] or ["No findings."]
    return "\n".join(lines)
