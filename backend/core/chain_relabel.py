"""Atomic chain-ID relabelling (swaps, cycles, renames) for gemmi structures.

All renames in a mapping happen *simultaneously*: every source chain is first moved to a unique
temporary name, then to its final ID, so ``A<->B`` swaps and ``A->B->C->A`` cycles need no manual
``Bnew`` intermediate step. Coordinates, HETATMs and residue order are untouched; gemmi's
``Structure.rename_chain`` keeps connections (SSBOND/LINK) and entity subchains consistent.
"""

from __future__ import annotations

import re
import string

import gemmi

CHAIN_ID_RE = re.compile(r"^[A-Za-z0-9]{1,4}$")
_FREE_POOL = list(string.ascii_uppercase + string.ascii_lowercase + string.digits)


class ChainRelabelError(ValueError):
    pass


def chain_names(st: gemmi.Structure) -> list[str]:
    return [ch.name for ch in st[0]] if len(st) else []


def relabel_chains_atomic(st: gemmi.Structure, mapping: dict[str, str]) -> dict[str, str]:
    """Rename chains of ``st`` in place according to ``mapping`` (old -> new), all at once.

    Chains not in ``mapping`` keep their IDs unless one of them collides with a target ID; such a
    chain is moved to a free ID. Returns that ``{displaced_old: new_free_id}`` map (usually empty).
    """
    mapping = {str(k).strip(): str(v).strip() for k, v in mapping.items() if str(k).strip() != str(v).strip()}
    if not mapping:
        return {}
    existing = chain_names(st)
    missing = [k for k in mapping if k not in existing]
    if missing:
        raise ChainRelabelError(f"Chain(s) not found: {', '.join(missing)}")
    bad = [v for v in mapping.values() if not CHAIN_ID_RE.match(v)]
    if bad:
        raise ChainRelabelError(f"Invalid chain ID(s) {', '.join(bad)}: must be 1-4 letters/digits")
    targets = list(mapping.values())
    if len(set(targets)) != len(targets):
        raise ChainRelabelError("Two chains cannot be given the same new ID")
    if len(set(existing)) != len(existing):
        raise ChainRelabelError("Structure has duplicate chain IDs; cannot relabel unambiguously")

    untouched = [c for c in existing if c not in mapping]
    taken = set(targets) | set(untouched)
    displaced: dict[str, str] = {}
    for c in untouched:
        if c in mapping.values():
            free = next((x for x in _FREE_POOL if x not in taken), None)
            if free is None:
                raise ChainRelabelError("No free chain ID available to move a colliding chain")
            displaced[c] = free
            taken.add(free)

    full = {**mapping, **displaced}
    temps = {old: f"~{i}" for i, old in enumerate(full)}
    for old, tmp in temps.items():
        st.rename_chain(old, tmp)
    for old, tmp in temps.items():
        st.rename_chain(tmp, full[old])
    return displaced


def reorder_chains(st: gemmi.Structure, order: list[str]) -> None:
    """Reorder chains of model 0 according to ``order`` (keeps chain data intact)."""
    if len(st) == 0:
        return
    model = st[0]
    by_name = {ch.name: ch.clone() for ch in model}
    while len(model):
        del model[len(model) - 1]
    for name in order:
        ch = by_name.pop(name, None)
        if ch is not None:
            model.add_chain(ch)
    for ch in by_name.values():
        model.add_chain(ch)


def describe_mapping(mapping: dict[str, str]) -> str:
    """Human summary: swaps as ``A<->B``, cycles as ``A->B->C->A``, plain renames as ``A->B``."""
    m = {k: v for k, v in mapping.items() if k != v}
    seen: set[str] = set()
    parts: list[str] = []
    for start in sorted(m):  # canonical: cycles start at the lowest chain ID
        if start in seen:
            continue
        chain = [start]
        seen.add(start)
        cur = m[start]
        while cur in m and cur not in seen:
            chain.append(cur)
            seen.add(cur)
            cur = m[cur]
        if cur == start and len(chain) == 2:
            parts.append(f"{chain[0]}<->{chain[1]}")
        elif cur == start:
            parts.append("->".join(chain + [start]))
        else:
            parts.append("->".join(chain + [cur]))
    return ", ".join(parts)
