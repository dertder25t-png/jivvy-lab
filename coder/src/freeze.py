"""Freeze guard: while a module is being generated or repaired, nothing in this process may open
a hidden test, a reference solution or the final exam. Opening one raises FreezeViolation."""
import os
import sys
from contextlib import contextmanager

from .config import path

_SEALED_DIRS = tuple(os.path.realpath(path(p)) + os.sep for p in ("data/eval/tasks", "data/final_exam"))
_state = {"depth": 0, "installed": False}


class FreezeViolation(RuntimeError):
    pass


def _hook(event, args):
    if not _state["depth"] or event != "open" or not args or not isinstance(args[0], (str, bytes, os.PathLike)):
        return
    p = os.path.realpath(os.fsdecode(args[0]))
    if p.startswith(_SEALED_DIRS):
        raise FreezeViolation(f"freeze guard: {p} was opened during generation")


@contextmanager
def sealed():
    if not _state["installed"]:
        sys.addaudithook(_hook)  # cannot be removed; it is inert while depth == 0
        _state["installed"] = True
    _state["depth"] += 1
    try:
        yield
    finally:
        _state["depth"] -= 1
