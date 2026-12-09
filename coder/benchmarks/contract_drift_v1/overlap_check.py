"""Held-out (tasks/) vs training (train_tasks/) leakage check: shared identifiers after dropping generic TS/React/test vocabulary."""
import re, pathlib
def ids(d):
    s = set()
    for p in pathlib.Path(d).rglob("*"):
        if p.is_file() and p.suffix in (".ts", ".tsx") and "mocks" not in p.parts:
            s |= set(re.findall(r"\b[A-Za-z][A-Za-z0-9]{3,}\b", p.read_text()))
    return s
held, tr = set(), set()
for d in pathlib.Path("tasks").iterdir(): held |= ids(d)
for d in pathlib.Path("train_tasks").iterdir(): tr |= ids(d)
# generic vocabulary = words present in >=3 tasks of EACH split (shared boilerplate), not domain names
def count(root):
    from collections import Counter
    c = Counter()
    for d in pathlib.Path(root).iterdir(): c.update(ids(d))
    return c
ch, ct = count("tasks"), count("train_tasks")
domain = sorted(w for w in held & tr if not (ch[w] >= 3 and ct[w] >= 3))
print("shared non-boilerplate identifiers:", domain)
