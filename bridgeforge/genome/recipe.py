"""94.G7: a composition design with blanks, used again for the next similar gene.

    {"schema": "bridgeforge-composition-recipe", "schema_version": 1, "name": "ship-for-a-faction-with-a-hull-mod",
     "parameters": {"ship": "the hull id", "weapons": "its own weapons the faction learns", ...},
     "design": {... a design of compose.py whose strings hold {ship} ...}}

`gene compose RECIPE --set ship=x_ship --set weapons=a,b` fills it in and builds the design that results; the composition's record
keeps the recipe's name, the SHA-256 of its parsed JSON (keys sorted) and the values, so two mods can be shown to come from one recipe. A blank that is a whole
list item (`"weapons": ["{weapons}"]`) takes a comma-separated list, empty for none. Every parameter is given, and every one is used.
"""
from __future__ import annotations

import hashlib
import json
import re

SCHEMA = "bridgeforge-composition-recipe"
SCHEMA_VERSION = 1
_BLANK = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class RecipeError(ValueError):
    """The recipe is malformed, or the values do not fit it."""


def parse_values(pairs: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for pair in pairs:
        name, equals, value = pair.partition("=")
        if not equals or not name.strip():
            raise RecipeError(f"--set takes NAME=VALUE, not {pair!r}")
        if name.strip() in values:
            raise RecipeError(f"--set gives {name.strip()} twice")
        values[name.strip()] = value.strip()
    return values


def _filled(node: object, values: dict[str, str], used: set[str]) -> object:
    def text(value: str) -> str:
        used.update(_BLANK.findall(value))
        return _BLANK.sub(lambda m: values[m.group(1)], value)

    if isinstance(node, str):
        return text(node)
    if isinstance(node, dict):
        made = {text(key): _filled(value, values, used) for key, value in node.items()}
        if len(made) != len(node):
            raise RecipeError("two keys of the recipe become one with these values")
        return made
    if isinstance(node, list):
        out: list = []
        for item in node:
            whole = _BLANK.fullmatch(item) if isinstance(item, str) else None
            if whole:
                used.add(whole.group(1))
                out += [part.strip() for part in values[whole.group(1)].split(",") if part.strip()]
            else:
                out.append(_filled(item, values, used))
        return out
    return node


def fill(recipe: dict, values: dict[str, str]) -> dict:
    """The design of `recipe` with `values`, marked with where it came from."""
    parameters, design = recipe.get("parameters"), recipe.get("design")
    if recipe.get("schema_version") != SCHEMA_VERSION or not isinstance(recipe.get("name"), str) or not recipe["name"].strip():
        raise RecipeError(f"a recipe is a {SCHEMA} {SCHEMA_VERSION} with a name")
    if not isinstance(parameters, dict) or not parameters or not isinstance(design, dict):
        raise RecipeError("a recipe has parameters ({name: what it is}) and a design")
    if "recipe" in design:
        raise RecipeError("a recipe's design may not say what recipe it is from")
    named = set(_BLANK.findall(json.dumps(design)))
    if named != set(parameters):
        raise RecipeError(f"the recipe's parameters and blanks differ: {', '.join(sorted(named ^ set(parameters)))}")
    if set(values) != set(parameters):
        raise RecipeError("--set must give each of the recipe's parameters: " + ", ".join(f"{k} ({v})" for k, v in parameters.items()))
    made = _filled(design, values, set())
    assert isinstance(made, dict)
    digest = hashlib.sha256(json.dumps(recipe, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return {**made, "recipe": {"name": recipe["name"], "sha256": digest, "values": dict(sorted(values.items()))}}
