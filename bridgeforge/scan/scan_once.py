"""One answer per scan for a question several checks ask (ROADMAP-3 95.7).

A scan only reads, so within one `scan_mod` the same question has one answer. Before this, each check asked again: the list of
provider mods (about 890 folders on Test1) was made 5 to 10 times per mod, and the hull, skin and weapon files were listed for each
check that needs them. `scan_mod` opens a scope; a function marked `once_per_scan` is worked out once in it. Outside a scan (a fixer,
which writes between two calls) it runs every time. Nothing is kept from one scan to the next.
"""
from __future__ import annotations

import functools
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, TypeVar

F = TypeVar("F", bound=Callable[..., Any])
_answers: ContextVar[dict[tuple, Any] | None] = ContextVar("scan_answers", default=None)


@contextmanager
def one_scan() -> Iterator[None]:
    """A new scope, also inside another scan's."""
    token = _answers.set({})
    try:
        yield
    finally:
        _answers.reset(token)


def once_per_scan(function: F) -> F:
    """`function` takes hashable arguments and returns a list or a dict. Each caller gets its own copy of it, not of what it holds."""
    @functools.wraps(function)
    def answered(*args: Any, **kwargs: Any) -> Any:
        answers = _answers.get()
        if answers is None:
            return function(*args, **kwargs)
        key = (function, args, tuple(sorted(kwargs.items())))
        if key not in answers:
            answers[key] = function(*args, **kwargs)
        return answers[key].copy()

    return answered  # type: ignore[return-value]
