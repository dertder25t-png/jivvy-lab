"""Changed-token labels for diff-distilled repair training (CPU only, no torch needed).

A repair pair is (task prompt, draft answer, repaired answer). The student is trained to write the
REPAIRED answer straight from the task prompt (no compiler output in its context), but the loss only
counts the repaired tokens that differ from the draft (plus an optional context window around each
edit). Tokens the model already wrote correctly carry no gradient, so the adapter only learns the fix.
"""
from difflib import SequenceMatcher

IGNORE = -100


def changed_mask(draft_ids: list, repair_ids: list, context: int = 0) -> list[bool]:
    """True for each repair token that was inserted or replaced relative to the draft.
    context > 0 also marks that many tokens on each side of an edit; a pure deletion
    (draft tokens dropped, nothing inserted) marks the repair tokens around the cut."""
    mask = [False] * len(repair_ids)
    sm = SequenceMatcher(a=draft_ids, b=repair_ids, autojunk=False)
    for tag, _i1, _i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        lo, hi = j1, j2
        if tag == "delete":  # nothing inserted: the tokens next to the cut are what changed
            lo, hi = j1 - 1, j1 + 1
        for j in range(max(0, lo - context), min(len(repair_ids), hi + context)):
            mask[j] = True
    return mask


def diff_labels(prompt_ids: list, repair_ids: list, draft_ids: list, context: int = 0,
                keep_eos: bool = True) -> tuple[list, list]:
    """(input_ids, labels) for one pair: prompt + repaired answer, labels only on changed tokens.
    keep_eos: the last repair token (end of turn) is always trained, so the answer still stops."""
    mask = changed_mask(draft_ids, repair_ids, context)
    if keep_eos and mask:
        mask[-1] = True
    labels = [IGNORE] * len(prompt_ids) + [t if m else IGNORE for t, m in zip(repair_ids, mask)]
    return list(prompt_ids) + list(repair_ids), labels


def changed_fraction(draft_ids: list, repair_ids: list) -> float:
    """Share of repair tokens that changed (0 = identical, 1 = rewritten)."""
    if not repair_ids:
        return 0.0
    return sum(changed_mask(draft_ids, repair_ids)) / len(repair_ids)
