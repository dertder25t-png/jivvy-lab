"""The router: a tiny classifier that decides, before the LLM runs,
  - which knowledge pack a request needs (typescript, react, node, general)
  - how hard it is (easy -> 7B, hard -> 14B or more thinking)
and how confident it is about each.

It's TF-IDF + logistic regression, so it trains in seconds on a CPU and needs no
downloads. Later you can swap in a small embedding model behind the same functions.

Usage:
  python -m src.router train
  python -m src.router predict "my useEffect runs twice"
  python -m src.router route --mode auto "stream a file through gzip"     # domain for the warm brains
"""
import argparse
import json
import re
import sys
import time

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import Pipeline, FeatureUnion

from .config import cfg, path

SEED = "data/router/seed.jsonl"


def _load(file=SEED):
    """Rows need text + pack. difficulty is optional (Stack Overflow rows don't have it)."""
    rows = [json.loads(l) for l in path(file).read_text().splitlines() if l.strip()]
    return [r["text"] for r in rows], [r["pack"] for r in rows], [r.get("difficulty") for r in rows]


def _make():
    # word n-grams catch "for loop", char n-grams catch ".py", "div>", "$HOME"
    feats = FeatureUnion([
        ("words", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
        ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True)),
    ])
    return Pipeline([("feats", feats), ("clf", LogisticRegression(max_iter=2000, C=5.0))])


def train(file=SEED, report=True):
    texts, packs, diffs = _load(file)
    pack_model, diff_model = _make(), _make()
    if report:
        folds = min(5, min(packs.count(p) for p in set(packs)))
        if folds >= 2:
            acc = cross_val_score(_make(), texts, packs, cv=folds).mean()
            print(f"pack accuracy (cross-val, {len(texts)} examples): {acc:.0%}")
    pack_model.fit(texts, packs)
    labeled = [(t, d) for t, d in zip(texts, diffs) if d]
    diff_model.fit([t for t, _ in labeled], [d for _, d in labeled])
    out = path(cfg()["router"]["model_path"])
    joblib.dump({"pack": pack_model, "difficulty": diff_model}, out)
    if report:
        print(f"saved -> {out.relative_to(path('.'))}")


_MODELS = None


def _models():
    global _MODELS
    if _MODELS is None:
        p = path(cfg()["router"]["model_path"])
        if not p.exists():
            train(report=False)
        _MODELS = joblib.load(p)
    return _MODELS


def _top(model, text):
    probs = model.predict_proba([text])[0]
    ranked = sorted(((str(c), float(p)) for c, p in zip(model.classes_, probs)), key=lambda x: -x[1])
    return ranked


def predict(text: str) -> dict:
    m = _models()
    packs = _top(m["pack"], text)
    diff = _top(m["difficulty"], text)
    return {
        "pack": packs[0][0],
        "pack_confidence": round(float(packs[0][1]), 3),
        "pack_ranking": [(p, round(float(c), 3)) for p, c in packs],
        "difficulty": diff[0][0],
        "difficulty_confidence": round(float(diff[0][1]), 3),
        "trusted": bool(packs[0][1] >= cfg()["router"]["confidence_threshold"]),
    }


# ---- domain routing for the warm "brains" (src/brains.py) ----------------------------------------
DOMAINS = ("ts", "react", "node", "general")
MODES = ("auto",) + DOMAINS
_PACK_TO_DOMAIN = {"typescript": "ts", "react": "react", "node": "node", "general": "general"}

# Deterministic signals, written from general knowledge of the three stacks (checked in this order).
_SIGNALS = {
    "react": [r"\bReact\b", r"\buse(?:State|Effect|Memo|Callback|Ref|Reducer|Context|LayoutEffect|Id|Transition|DeferredValue|SyncExternalStore)\b",
              r"\b[Hh]ook\b", r"\bJSX\b|\bTSX\b|\.tsx\b", r"</[A-Za-z][\w.]*>|<[A-Za-z][\w.]*\s*/>",
              r"<(?:div|span|button|input|form|ul|ol|li|table|label|select|textarea|dialog)\b",
              r"\b(?:[Cc]omponents?|props|[Rr]e-renders?)\b", r"\baria-[a-z]+|\brole=", r"\b(?:unmounts?|mounted)\b"],
    "node": [r"\bnode:[a-z_/]+", r"\bNode(?:\.js)?\b", r"\b(?:fs|child_process|worker_threads|readline|zlib)\b",
             r"\b(?:[Ff]ile ?[Ss]ystem|director(?:y|ies)|[Ff]ile paths?)\b", r"\bHTTP (?:server|handler|request)|\bcreateServer\b|\b(?:IncomingMessage|ServerResponse)\b",
             r"\b(?:Buffer|EventEmitter|Readable|Writable|Transform|AbortSignal)\b", r"\bprocess\.(?:env|argv|exit|cwd|on)\b|\bstd(?:in|out|err)\b",
             r"\b[Ss]treams?\b|\bbackpressure\b", r"\bCLI\b|\b[Cc]ommand[- ]line\b|\bargv\b",
             r"(?<![\w])\.env\b|\b[Ee]nvironment variables?\b", r"\b[Ff]iles?\b[^.\n]{0,40}\b(?:disk|missing|read|written)\b|\b[Rr]eads? (?:a |the )?(?:\w+ )?files?\b|\b(?:tar|zip)\b",
             r"\brootDir\b|\b(?:[Aa]bsolute|[Rr]elative) paths?\b|\bbackslash(?:es)?\b", r"\breq\b|\b[Ss]erver\b"],
    "ts": [r"\bTypeScript\b", r"\btype-level\b|\bgenerics?\b|\btype-safe\b", r":\s*(?:string|number|boolean|unknown|never|void)\b",
           r"\b(?:interface|readonly|keyof|infer|extends)\b", r"\b[Ee]xport\b[^.\n]*\b(?:function|class|type)\b|\b[Ee]xport `?\w+[(<]"],
}


# UI vocabulary that also shows up outside React: it takes two different kinds to call a prompt React.
_UI_WEAK = [r"\b[Rr]ender(?:s|ed|ing)?\b", r"\b(?:button|textarea|input|checkbox|checklist|table|label|dialog|dropdown|tooltip|modal)s?\b",
            r"\b(?:click(?:s|ed|ing)?|keyboard|focus(?:es|ed)?)\b", r"<[a-z][a-z0-9]*>", r"\bon[A-Z]\w*(?:Change|Submit|Click|Select\w*|Complete)\b"]


def signal_scores(text: str) -> dict:
    s = {d: sum(bool(re.search(p, text)) for p in pats) for d, pats in _SIGNALS.items()}
    weak = sum(bool(re.search(p, text)) for p in _UI_WEAK)
    s["react"] += weak if (weak >= 2 or s["react"]) else 0
    return s


def route_domain(text: str, mode: str = "auto") -> dict:
    """mode = auto | ts | react | node | general. auto: regex signals first; the TF-IDF classifier above (CPU,
    no VRAM) only for prompts with no signal at all. A manual mode is passed straight through."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    t0 = time.perf_counter()
    if mode != "auto":
        domain, how = mode, "manual"
    else:
        s = signal_scores(text)
        # React and Node signals are specific; plain TypeScript signals appear in all three, so they decide last.
        if s["react"] >= 2 or (s["react"] and s["react"] >= s["node"]):
            domain, how = "react", "rules"
        elif s["node"]:
            domain, how = "node", "rules"
        elif s["ts"]:
            domain, how = "ts", "rules"
        else:
            domain, how = _PACK_TO_DOMAIN.get(predict(text)["pack"], "general"), "tfidf"
    return {"domain": domain, "how": how, "ms": round((time.perf_counter() - t0) * 1000, 2)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("train")
    p = sub.add_parser("predict")
    p.add_argument("text", nargs="+")
    r = sub.add_parser("route")
    r.add_argument("--mode", choices=MODES, default="auto")
    r.add_argument("text", nargs="+")
    a = ap.parse_args(argv)
    if a.cmd == "train":
        train()
    elif a.cmd == "route":
        print(json.dumps(route_domain(" ".join(a.text), a.mode)))
    else:
        print(json.dumps(predict(" ".join(a.text)), indent=2))


if __name__ == "__main__":
    sys.exit(main())
