"""Tolerant extraction of `{path: content}` from a model reply.
Accepted ways to name a fenced block's file:
  1. first line inside the fence:  // FILE: src/a.ts   (also `# FILE:`, `/* FILE: .. */`)
  2. the nearest non-empty line BEFORE the fence:  `// FILE: src/a.ts`, `### src/a.ts`, `**src/a.ts**`, `File: src/a.ts`, `` `src/a.ts` ``
  3. a path in the fence info string:  ```tsx // src/a.ts  /  ```ts:src/a.ts  /  ```ts title="src/a.ts"
Unnamed blocks are ignored. The last block wins when a path repeats."""
import re

PATH = r"(?:\./)?[\w.\-]+(?:/[\w.\-]+)*\.(?:tsx?|jsx?|json)"
FENCE = re.compile(r"^[ \t]*```([^\n]*)\n(.*?)^[ \t]*```[ \t]*$", re.S | re.M)
INSIDE = re.compile(r"\A[ \t]*(?://|#|/\*)\s*FILE:\s*(" + PATH + r")\s*(?:\*/)?[ \t]*\n")
BEFORE = re.compile(r"^[ \t#*>`_\-]*(?://\s*)?(?:FILE|File|file|Filename|filename)?\s*:?\s*[*`_]*\s*[*`_]*(" + PATH + r")[*`_:]*\s*$")
INFO = re.compile(r"(" + PATH + r")")


def _clean(p: str) -> str:
    return p[2:] if p.startswith("./") else p


def parse_files(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in FENCE.finditer(text):
        info, body = m.group(1), m.group(2)
        path = None
        mi = INSIDE.match(body)
        if mi:
            path, body = mi.group(1), body[mi.end():]
        else:
            prev = [ln for ln in text[:m.start()].splitlines() if ln.strip()][-1:]
            mb = BEFORE.match(prev[0]) if prev else None
            if mb:
                path = mb.group(1)
            elif INFO.search(info):
                path = INFO.search(info).group(1)
        if path:
            out[_clean(path)] = body
    return out
