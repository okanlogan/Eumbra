"""Which model chain corresponds to which native chain: sequence rules and the search for the lowest complex RMSD.

1. Sequence decides which pairs are allowed (``chain_compatibility``): at least 30 % identity, and an alignment better
   than chance. A model chain may only be paired with the native
   chains it resembles most, so alpha never replaces beta because it fits better. Among near-identical chains, one
   without substitutions is preferred over one with substitutions.
2. As many chains as possible are paired, each at most once.
3. Of all such assignments, the one with the lowest C-alpha RMSD after ONE rigid fit of the whole complex wins
   (``search``). Chain IDs only break exact ties.

The search is a branch-and-bound. It adds one chain pair at a time and drops a partial assignment as soon as its
lowest possible RMSD is above the best complete one. That limit is safe: the squared error of a fit can only grow when
pairs are added, by at least the error of each pair fitted alone. If the search ends, the result is the global optimum
(``optimal``). If it needs more than ``MAX_EVALUATIONS`` steps, the best assignment found so far is returned and
labelled as heuristic. The starting point comes from fitting every allowed chain pair, assigning the other chains with
the Hungarian algorithm, refitting, and exchanging chains two by two.

All sums over residues are additive, so the RMSD of an assignment needs only one 3x3 singular value decomposition.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Sequence

import numpy as np
from Bio.Align import PairwiseAligner
from scipy.optimize import linear_sum_assignment

from ..engines.rmsd import _ALIGNER, _BLOSUM62, _resname_to_aa1, match_residues, residue_number

# Lowest sequence identity over the aligned C-alpha pairs. Below it chains are never paired.
MIN_PAIR_IDENTITY = 0.3
MIN_PAIR_ATOMS = 3
# Highest expected number of chance matches as good as this one (BLOSUM62, gap 11/1, lambda 0.267, K 0.041).
MAX_E_VALUE = 1e-3
_LOCAL = PairwiseAligner(mode="local", substitution_matrix=_BLOSUM62, open_gap_score=-12.0, extend_gap_score=-1.0)
# A model chain may be paired with native chains whose similarity is at most this much below its best one.
SIMILARITY_MARGIN = 0.1
# Chain pairs evaluated before the search gives up the proof of optimality.
MAX_EVALUATIONS = 300_000
# Largest number of chain pairs used as starting fits.
MAX_STARTS = 400
# Assignments within this RMSD (A) of the best one are reported as equivalent (symmetry).
EQUIVALENT_RMSD = 0.1
# RMSD differences below this are rounding noise.
TIE_RMSD = 1e-5
MAX_LISTED = 10


# -- Sequences --------------------------------------------------------------------------------------------


@dataclass
class ChainTrace:
    """C-alpha trace of one chain."""

    letters: str
    atoms: list[Any]
    xyz: np.ndarray
    numbers: list[tuple[int, str]]  # residue number and insertion code


def trace(chain: Any) -> ChainTrace:
    """Trace of a Biopython chain."""
    residues = [r for r in chain if "CA" in r]
    atoms = [r["CA"] for r in residues]
    xyz = np.array([a.get_coord() for a in atoms], dtype=np.float64).reshape(-1, 3)
    return ChainTrace("".join(_resname_to_aa1(r.get_resname()) for r in residues), atoms, xyz, [residue_number(r) for r in residues])


@dataclass(frozen=True)
class SequenceMatch:
    model_index: np.ndarray
    native_index: np.ndarray
    identity: float  # identical / aligned residues
    similarity: float  # identical residues / length of the shorter chain
    substitutions: int  # different residues between identical neighbours, not next to a gap
    renumbered: bool = False  # the residue numbers changed what the alignment paired


def match_sequences(model: str, native: str) -> SequenceMatch:
    if model == native:
        index = np.arange(len(model))
        return SequenceMatch(index, index, float(bool(model)), float(bool(model)), 0)
    if not model or not native:
        empty = np.arange(0)
        return SequenceMatch(empty, empty, 0.0, 0.0, 0)
    blocks = list(zip(*_ALIGNER.align(model, native)[0].aligned))
    mi = np.concatenate([np.arange(a, b) for (a, b), _ in blocks])
    ni = np.concatenate([np.arange(a, b) for _, (a, b) in blocks])
    same = np.array([model[i] == native[j] != "X" for i, j in zip(mi, ni)])
    substitutions, start = 0, 0
    for (a, b), _ in blocks:  # an alignment can shift residues next to a gap: these are no substitutions
        block = same[start : start + b - a]
        for k in range(3, len(block) - 3):
            known = "X" not in (model[mi[start + k]], native[ni[start + k]])
            substitutions += bool(known and not block[k] and block[k - 3 : k].all() and block[k + 1 : k + 4].all())
        start += b - a
    count = int(same.sum())
    return SequenceMatch(mi, ni, count / len(same), count / min(len(model), len(native)), substitutions)


def related(model: str, native: str, match: SequenceMatch) -> bool:
    """Whether two chains share more than chance.

    Identity over aligned residues alone does not tell: a global alignment of unrelated chains with gaps often exceeds
    30 %. The local alignment score has a known chance distribution (Karlin-Altschul, as in BLAST).
    """
    if len(match.model_index) < MIN_PAIR_ATOMS or match.identity < MIN_PAIR_IDENTITY:
        return False
    contiguous = all((np.diff(i) == 1).all() for i in (match.model_index, match.native_index))
    if match.similarity >= 0.9 and contiguous:  # short peptides never reach a significant score
        return True
    score = _LOCAL.score(model, native)
    return bool(0.041 * len(model) * len(native) * np.exp(-0.267 * score) < MAX_E_VALUE)


@dataclass
class Compatibility:
    allowed: np.ndarray  # bool, model x native
    substituted: np.ndarray  # bool: pair has substitutions although the model chain has a partner without
    matches: dict[tuple[int, int], SequenceMatch]


def by_number(match: SequenceMatch, model: ChainTrace, native: ChainTrace) -> SequenceMatch:
    """The match with the residue pairs that the residue numbers support (engines.rmsd.match_residues)."""
    if model.letters == native.letters:
        return match
    aligned = list(zip(match.model_index.tolist(), match.native_index.tolist()))
    pairs, _ = match_residues(model.letters, model.numbers, native.letters, native.numbers, aligned)
    if pairs == aligned:
        return match
    mi, ni = np.array(pairs).T
    return replace(match, model_index=mi, native_index=ni, renumbered=True)


def chain_compatibility(model_traces: Sequence[ChainTrace], native_traces: Sequence[ChainTrace]) -> Compatibility:
    """Pairs of chains that may correspond, and their residue pairs."""
    model, native = [t.letters for t in model_traces], [t.letters for t in native_traces]
    cache: dict[tuple[str, str], SequenceMatch] = {}
    kin: dict[tuple[str, str], bool] = {}
    counts = {s: Counter(s) for s in {*model, *native}}
    shape = len(model), len(native)
    allowed, substituted = np.zeros(shape, dtype=bool), np.zeros(shape, dtype=bool)
    matches: dict[tuple[int, int], SequenceMatch] = {}
    for i, m in enumerate(model):
        # Most promising first. The shared composition is an upper limit of the identical residues, which saves most
        # alignments between unrelated chains.
        limit = {n: (counts[m] & counts[n]).total() / max(1, min(len(m), len(n))) for n in set(native)}
        best, found = 0.0, {}
        for n in sorted(limit, key=lambda n: (n != m, -limit[n], n)):
            if limit[n] < max(best - SIMILARITY_MARGIN, 0.0) and n != m:
                continue
            if (m, n) not in cache:
                cache[(m, n)] = match_sequences(m, n)
            found[n] = cache[(m, n)]
            if (m, n) not in kin:
                kin[(m, n)] = m == n and len(m) >= MIN_PAIR_ATOMS or related(m, n, found[n])
            if kin[(m, n)]:
                best = max(best, found[n].similarity)
        row = {
            n: s for n, s in found.items()
            if s.similarity >= best - SIMILARITY_MARGIN and kin[(m, n)]
        }
        clean = any(s.substitutions == 0 for s in row.values())
        for j, n in enumerate(native):
            if n in row:
                matches[(i, j)] = by_number(row[n], model_traces[i], native_traces[j])
                allowed[i, j] = True
                substituted[i, j] = clean and row[n].substitutions > 0
    return Compatibility(allowed, substituted, matches)


def chain_groups(allowed: np.ndarray, model_ids: Sequence[str], native_ids: Sequence[str]) -> list[dict[str, list[str]]]:
    """Groups of interchangeable chains: connected parts of the table of allowed pairs."""
    groups, left = [], set(range(len(native_ids)))
    while left:
        native, model, grow = {min(left)}, set(), True
        while grow:
            new_model = {int(i) for j in native for i in np.flatnonzero(allowed[:, j])}
            new_native = native | {int(j) for i in new_model for j in np.flatnonzero(allowed[i])}
            grow = new_model != model or new_native != native
            model, native = new_model, new_native
        left -= native
        groups.append(dict(native=[native_ids[j] for j in sorted(native)], model=[model_ids[i] for i in sorted(model)]))
    return groups


# -- Search -----------------------------------------------------------------------------------------------


@dataclass
class PairSums:
    """Sums over the matched residues of every chain pair (rows x columns), enough for any rigid fit."""

    n: np.ndarray
    p: np.ndarray  # sum of model coordinates
    q: np.ndarray  # sum of native coordinates
    pq: np.ndarray  # sum of outer products model x native
    sq: np.ndarray  # sum of squared lengths of both

    @classmethod
    def build(cls, shape: tuple[int, int], coords: dict[tuple[int, int], tuple[np.ndarray, np.ndarray]]) -> "PairSums":
        out = cls(np.zeros(shape), np.zeros((*shape, 3)), np.zeros((*shape, 3)), np.zeros((*shape, 3, 3)), np.zeros(shape))
        for key, (P, Q) in coords.items():
            out.n[key], out.p[key], out.q[key] = len(P), P.sum(axis=0), Q.sum(axis=0)
            out.pq[key], out.sq[key] = P.T @ Q, (P * P).sum() + (Q * Q).sum()
        return out

    def swapped(self) -> "PairSums":
        """The same with the native chains as rows."""
        return PairSums(self.n.T, self.q.transpose(1, 0, 2), self.p.transpose(1, 0, 2), self.pq.transpose(1, 0, 3, 2), self.sq.T)

    def take(self, rows: Any, cols: Any) -> "PairSums":
        return PairSums(self.n[rows, cols], self.p[rows, cols], self.q[rows, cols], self.pq[rows, cols], self.sq[rows, cols])

    def plus(self, o: "PairSums") -> "PairSums":
        return PairSums(self.n + o.n, self.p + o.p, self.q + o.q, self.pq + o.pq, self.sq + o.sq)

    def total(self) -> "PairSums":
        return PairSums(*(x.sum(axis=0) for x in (self.n, self.p, self.q, self.pq, self.sq)))

    def error(self, fit: bool = True) -> np.ndarray:
        """Sum of squared distances, after the best rigid fit or in place."""
        if not fit:
            return np.maximum(self.sq - 2.0 * np.trace(self.pq, axis1=-2, axis2=-1), 0.0)
        n = np.maximum(self.n, 1.0)
        cov = self.pq - self.p[..., :, None] * self.q[..., None, :] / n[..., None, None]
        s = np.linalg.svd(cov, compute_uv=False)
        proper = s[..., 0] + s[..., 1] + np.where(np.linalg.det(cov) < 0, -s[..., 2], s[..., 2])
        return np.maximum(self.sq - ((self.p**2).sum(-1) + (self.q**2).sum(-1)) / n - 2.0 * proper, 0.0)

    def transform(self) -> tuple[np.ndarray, np.ndarray]:
        """(R, t) of the best rigid fit for the sums of one assignment."""
        mp, mq = self.p / self.n, self.q / self.n
        U, _, Vt = np.linalg.svd(self.pq - self.n * np.outer(mp, mq))
        R = Vt.T @ np.diag([1.0, 1.0, np.sign(np.linalg.det(Vt.T @ U.T)) or 1.0]) @ U.T
        return R, mq - R @ mp

    def error_at(self, R: np.ndarray, t: np.ndarray) -> np.ndarray:
        """Sum of squared distances of every pair at a given transform of the model."""
        value = self.sq + self.n * (t @ t) + 2.0 * (self.p @ R.T) @ t - 2.0 * self.q @ t - 2.0 * np.einsum("ij,...ji->...", R, self.pq)
        return np.maximum(value, 0.0)


@dataclass
class SearchResult:
    pairs: list[tuple[int, int]]  # (model index, native index)
    rmsd: float
    method: str  # only_assignment | branch_and_bound | heuristic
    optimal: bool
    evaluated: int
    equivalent: list[tuple[float, list[tuple[int, int]]]] = field(default_factory=list)  # other assignments, best first
    equivalent_count: int = 0


def search(
    sums: PairSums,
    compat: Compatibility,
    *,
    fit: bool = True,
    model_ids: Sequence[str],
    native_ids: Sequence[str],
    max_evaluations: int = MAX_EVALUATIONS,
) -> SearchResult:
    """Assignment with the most chain pairs, the fewest avoidable substitutions and the lowest complex RMSD."""
    allowed, substituted = compat.allowed, compat.substituted
    if not allowed.any():
        raise ValueError("No sequence-compatible chain pairs (identity >= 30%) between the structures")
    flipped = allowed.shape[0] > allowed.shape[1]  # the side with fewer chains gives the rows
    if flipped:
        allowed, substituted, sums = allowed.T, substituted.T, sums.swapped()
    n_rows, n_cols = allowed.shape
    big = 10.0 * (n_rows + 1)
    base = np.where(allowed, np.where(substituted, 1.0, 0.0), big)
    r, c = linear_sum_assignment(base)
    size = int(allowed[r, c].sum())
    max_substituted = int(substituted[r, c][allowed[r, c]].sum())

    def as_pairs(assignment: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
        return sorted(((b, a) if flipped else (a, b) for a, b in assignment), key=lambda p: (p[1], p[0]))

    # Exact ties: most chains that keep their ID, then the order of the IDs.
    def tie_key(pairs: list[tuple[int, int]]) -> tuple:
        named = [(native_ids[b], model_ids[a]) for a, b in pairs]
        return -sum(x == y for x, y in named), sorted(named)

    found: dict[tuple[tuple[int, int], ...], float] = {}
    best = np.inf

    def add(assignment: Iterable[tuple[int, int]], value: float) -> None:
        nonlocal best
        key = tuple(sorted(assignment))
        found[key] = value
        best = min(best, value)
        if len(found) > 5000:
            for k in [k for k, v in found.items() if v > best + EQUIVALENT_RMSD]:
                del found[k]

    def value_of(assignment: Sequence[tuple[int, int]]) -> float:
        total = sums.take([a for a, _ in assignment], [b for _, b in assignment]).total()
        return float(np.sqrt(total.error(fit) / total.n)) if total.n >= MIN_PAIR_ATOMS else np.inf

    def valid(assignment: Sequence[tuple[int, int]]) -> bool:
        return len(assignment) == size and sum(bool(substituted[p]) for p in assignment) == max_substituted

    # Starting points. The penalty keeps the number of pairs and substitutions ahead of the geometry.
    alone = np.where(allowed, sums.error(fit), np.inf)
    starts = sorted(zip(*np.nonzero(allowed)), key=lambda p: (alone[p] / sums.n[p], p))
    starts = starts[:MAX_STARTS] if fit else []

    def assign(R: np.ndarray, t: np.ndarray) -> list[tuple[int, int]]:
        cost = np.where(allowed, sums.error_at(R, t) / np.maximum(sums.n, 1.0), 0.0)
        step = 1.0 + cost.max() * n_rows
        rows, cols = linear_sum_assignment(cost + step * base)
        return [(int(a), int(b)) for a, b in zip(rows, cols) if allowed[a, b]]

    seeds = [assign(np.eye(3), np.zeros(3))] if not fit else []
    for a, b in starts:
        R, t = sums.take(a, b).transform()
        current: list[tuple[int, int]] = []
        for _ in range(10):
            new = assign(R, t)
            if new == current:
                break
            current = new
            R, t = sums.take([x for x, _ in current], [y for _, y in current]).total().transform()
        seeds.append(current)
    unique = {tuple(sorted(s)) for s in seeds}
    for s in unique:
        if valid(s):
            add(s, value_of(s))

    # Exchange chains two by two, or move one to a free partner, as long as this lowers the RMSD.
    if size > 1 and found:
        for s in sorted(found, key=lambda k: (found[k], k))[:3]:
            current, value = list(s), found[s]
            while True:
                options = []
                used = {b for _, b in current}
                for x in range(size):
                    a, b = current[x]
                    for y in range(x + 1, size):
                        a2, b2 = current[y]
                        if allowed[a, b2] and allowed[a2, b]:
                            options.append([*current[:x], (a, b2), *current[x + 1 : y], (a2, b), *current[y + 1 :]])
                    options += [[*current[:x], (a, int(f)), *current[x + 1 :]] for f in np.flatnonzero(allowed[a]) if f not in used]
                options = [o for o in options if valid(o)]
                if not options:
                    break
                idx = np.array(options)
                picked = sums.take(idx[..., 0], idx[..., 1])
                n = picked.n.sum(1)
                values = np.sqrt(PairSums(n, picked.p.sum(1), picked.q.sum(1), picked.pq.sum(1), picked.sq.sum(1)).error(fit) / n)
                k = int(np.argmin(values))
                if values[k] >= value - TIE_RMSD:
                    break
                current, value = options[k], float(values[k])
                add(current, value)

    # Branch and bound. Rows with few possible partners first, then long ones: they fix the geometry early.
    order = sorted(range(n_rows), key=lambda a: (int(allowed[a].sum()), -sums.n[a].max(), a))
    order = [a for a in order if allowed[a].any()]
    options = [np.flatnonzero(allowed[a]) for a in order]
    row_error = [float(alone[a, cols].min()) for a, cols in zip(order, options)]
    row_n = [float(sums.n[a, cols].max()) for a, cols in zip(order, options)]
    skips = len(order) - size
    rest_n = [sum(row_n[d:]) for d in range(len(order) + 1)]

    def rest_error(depth: int, skips_left: int) -> float:  # any row may still be one of those left out
        errors = sorted(row_error[depth:])
        return sum(errors[: len(errors) - skips_left]) if skips_left else sum(errors)

    rest = [[rest_error(d, k) if k <= len(order) - d else np.inf for k in range(skips + 1)] for d in range(len(order) + 1)]
    only = int(allowed.sum()) == size
    evaluated, complete = 0, True
    zero = PairSums(np.zeros(()), np.zeros(3), np.zeros(3), np.zeros((3, 3)), np.zeros(()))
    stack: list[tuple[float, int, PairSums, tuple[tuple[int, int], ...], int, int]] = [(0.0, 0, zero, (), skips, max_substituted)]
    while stack:
        low, depth, partial, chosen, skips_left, sub_left = stack.pop()
        if low > best + EQUIVALENT_RMSD:
            continue
        if depth == len(order):
            add(chosen, low)
            continue
        if evaluated >= max_evaluations:
            complete = False
            break
        a = order[depth]
        used = {b for _, b in chosen}
        cols = np.array([b for b in options[depth] if b not in used and substituted[a, b] <= sub_left], dtype=int)
        children = []
        if len(cols):
            grown = partial.plus(sums.take(np.full(len(cols), a), cols))
            lows = np.sqrt((grown.error(fit) + rest[depth + 1][skips_left]) / np.maximum(grown.n + rest_n[depth + 1], 1.0))
            evaluated += len(cols)
            for k, b in enumerate(cols):
                if lows[k] <= best + EQUIVALENT_RMSD:
                    state = PairSums(grown.n[k], grown.p[k], grown.q[k], grown.pq[k], grown.sq[k])
                    children.append((float(lows[k]), depth + 1, state, (*chosen, (a, int(b))), skips_left, sub_left - int(substituted[a, b])))
        if skips_left:
            low = float(np.sqrt((partial.error(fit) + rest[depth + 1][skips_left - 1]) / max(partial.n + rest_n[depth + 1], 1.0)))
            children.append((low, depth + 1, partial, chosen, skips_left - 1, sub_left))
        stack += sorted(children, key=lambda s: -s[0])  # the most promising one is taken next

    ranked = [(v, as_pairs(k)) for k, v in found.items() if v <= best + EQUIVALENT_RMSD and np.isfinite(v)]
    if not ranked:
        raise ValueError("Fewer than three matched C-alpha atoms between the structures")
    winner = min((p for v, p in ranked if v <= best + TIE_RMSD), key=tie_key)
    others = sorted(((v, p) for v, p in ranked if p != winner), key=lambda x: (round(x[0], 5), tie_key(x[1])))
    return SearchResult(
        pairs=winner,
        rmsd=float(best),
        method="only_assignment" if only else "branch_and_bound" if complete else "heuristic",
        optimal=only or complete,
        evaluated=evaluated,
        equivalent=others[:MAX_LISTED],
        equivalent_count=len(others),
    )
