"""Forensic audit of a native/model structure pair: residue correspondence, four RMSD flavours, topology.

Usage (repo root):
    .venv\\Scripts\\python tools\\alignment_forensics.py <native.pdb|cif> <model.pdb|cif> [--windows 1-20,190-215,340-380]

Proves where a large RMSD comes from instead of taking it on faith:
  1. Residue/atom correspondence table (sequence-aligned pairs) in chosen windows, with checks for
     resname mismatches, register (numbering-offset) shifts, and pairs that straddle a chain break.
  2. Per chain and complex: (a) full-length CA RMSD (all pairs, = PyMOL `align ... cycles=0`),
     (b) PyMOL-equivalent pruned CA RMSD (5 cycles, reject d > 2.0 x RMSD) + fraction retained,
     (c) USalign structural core (aligned length + RMSD) re-derived from USalign's own residue pairs,
     (d) backbone N/CA/C/O and heavy-atom RMSD with atoms matched strictly by (pair, atom name).
  3. Topology: chain breaks, USalign circular-permutation mode (-mm 3) vs sequential TM, per-segment
     inter-chain contact partners in native vs model (domain-swap check), secondary-structure agreement.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import load_config  # noqa: E402
from backend.core import superpose as sp  # noqa: E402
from backend.core.plots import compute_secondary_structure_5state  # noqa: E402
from backend.core.structure_io import extract_single_chain_pdb, load_structure, to_biopython  # noqa: E402
from backend.engines.base import subprocess_hidden_kwargs  # noqa: E402
from backend.engines.rmsd import _aligned_ca_pairs  # noqa: E402
from backend.engines.usalign import USALIGN_ENGINE  # noqa: E402

BACKBONE = ("N", "CA", "C", "O")


def rid(res) -> str:
    het, num, icode = res.id
    return f"{num}{icode.strip()}"


def usalign_raw(exe: Path, a: Path, b: Path, *extra: str) -> str:
    proc = subprocess.run([str(exe), str(a), str(b), *extra], capture_output=True, text=True, timeout=300, **subprocess_hidden_kwargs())
    return proc.stdout


def usalign_pairs(stdout: str) -> list[tuple[int, int]]:
    """Index pairs (model_idx, native_idx) from USalign's 3-line alignment block (sequential order)."""
    lines = [ln.rstrip("\n") for ln in stdout.splitlines()]
    idx = next(i for i, ln in enumerate(lines) if ln.startswith('(":" denotes'))
    s1, s2 = lines[idx + 1], lines[idx + 3]
    i1 = i2 = 0
    out = []
    for c1, c2 in zip(s1, s2):
        if c1 != "-" and c2 != "-":
            out.append((i1, i2))
        if c1 != "-":
            i1 += 1
        if c2 != "-":
            i2 += 1
    return out


def tm_line(stdout: str) -> tuple[float, int, float]:
    tm = float(re.search(r"TM-score=\s*([\d.]+)\s*\(normalized by length of Structure_2", stdout).group(1))
    m = re.search(r"Aligned length=\s*(\d+),\s*RMSD=\s*([\d.]+)", stdout)
    return tm, int(m.group(1)), float(m.group(2))


def fit_rmsd(P: np.ndarray, Q: np.ndarray) -> float:
    R, t = sp.kabsch(P, Q)
    return sp.rmsd(sp.apply_transform(P, R, t), Q)


def atom_pairs(cm, cn, names: tuple[str, ...] | None):
    """Match atoms strictly by atom name within each aligned residue pair (never by file order)."""
    P, Q = [], []
    for a, b in zip(cm, cn):
        rm, rn = a.get_parent(), b.get_parent()
        if names is None and rm.get_resname() != rn.get_resname():
            continue  # side-chain atoms are only comparable between identical residue types
        wanted = names or tuple(at.get_id() for at in rn if at.element != "H")
        for nm in wanted:
            if nm in rm and nm in rn:
                P.append(rm[nm].get_coord())
                Q.append(rn[nm].get_coord())
    return np.array(P, dtype=np.float64), np.array(Q, dtype=np.float64)


def chain_breaks(chain) -> list[tuple[str, str, float]]:
    out = []
    res = [r for r in chain if "CA" in r]
    for a, b in zip(res, res[1:]):
        d = float(np.linalg.norm(a["CA"].get_coord() - b["CA"].get_coord()))
        if d > 4.2:
            out.append((rid(a), rid(b), round(d, 1)))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("native", type=Path)
    ap.add_argument("model", type=Path)
    ap.add_argument("--windows", default="1-20,190-215,340-380", help="native residue-number windows for the pairing table")
    args = ap.parse_args()

    cfg = load_config()
    exe, _ = USALIGN_ENGINE.find_executable(cfg)
    if exe is None:
        print("USalign not found", file=sys.stderr)
        return 2

    nat = load_structure(args.native)
    mod = load_structure(args.model)
    nb = to_biopython(nat.analysis_structure, "n")[0]
    mb = to_biopython(mod.analysis_structure, "m")[0]
    work = Path(tempfile.mkdtemp(prefix="eumbra_forensics_"))

    print(f"native {args.native.name}: chains {[(c.id, len(c)) for c in nb]}")
    print(f"model  {args.model.name}: chains {[(c.id, len(c)) for c in mb]}")

    tm = USALIGN_ENGINE.analyze_complex(mod, nat, work, cfg)
    usal_map = [(c.model_chain, c.native_chain) for c in tm.chain_pairs]
    mapping = sp.optimal_chain_mapping({c.id: c for c in mb}, {c.id: c for c in nb})
    print(f"\nchain mapping  USalign -mm 1 -ter 1: {usal_map}   (complex TM {tm.complex_tm:.4f})")
    print(f"               superpose.optimal  : {mapping.pairs}   (agree: {sorted(usal_map) == sorted(mapping.pairs)})")

    windows = [tuple(int(x) for x in w.split("-")) for w in args.windows.split(",") if w]
    rows_all = {"full": ([], []), "bb": ([], []), "heavy": ([], [])}
    print("\n=== 1. residue correspondence (sequence-aligned, BLOSUM62 global, 1:1 CA) ===")
    per_chain = []
    for m_id, n_id in usal_map:
        cm, cn = _aligned_ca_pairs(mb[m_id], nb[n_id])
        mism = [(rid(a.get_parent()), a.get_parent().get_resname(), rid(b.get_parent()), b.get_parent().get_resname()) for a, b in zip(cm, cn) if a.get_parent().get_resname() != b.get_parent().get_resname()]
        offsets = [a.get_parent().id[1] - b.get_parent().id[1] for a, b in zip(cm, cn)]
        uniq = sorted(set(offsets))
        # A pair straddles a break if consecutive native pairs jump a break while the model side does not (or v.v.)
        straddle = 0
        for (a1, b1), (a2, b2) in zip(zip(cm, cn), list(zip(cm, cn))[1:]):
            dn = b2.get_parent().id[1] - b1.get_parent().id[1]
            dm = a2.get_parent().id[1] - a1.get_parent().id[1]
            if dn != dm:
                straddle += 1
        print(f"\n{m_id}->{n_id}: {len(cm)} pairs | resname mismatches {len(mism)} {mism[:4]} | model-native numbering offsets {uniq} | register jumps {straddle}")
        for lo, hi in windows:
            sel = [(a, b) for a, b in zip(cm, cn) if lo <= b.get_parent().id[1] <= hi]
            if sel:
                cells = " ".join(f"{b.get_parent().get_resname()}{rid(b.get_parent())}<->{a.get_parent().get_resname()}{rid(a.get_parent())}" for a, b in sel[:6])
                tail = " ..." if len(sel) > 6 else ""
                print(f"   native {lo}-{hi} ({len(sel)} pairs): {cells}{tail}")
        P = np.array([a.get_coord() for a in cm]); Q = np.array([b.get_coord() for b in cn])
        full = fit_rmsd(P, Q)
        pr = sp.iterative_pruned_fit(P, Q)
        Pb, Qb = atom_pairs(cm, cn, BACKBONE)
        Ph, Qh = atom_pairs(cm, cn, None)
        mfile = extract_single_chain_pdb(mod.analysis_structure, m_id, work / f"m_{m_id}.pdb")
        nfile = extract_single_chain_pdb(nat.analysis_structure, n_id, work / f"n_{n_id}.pdb")
        out = usalign_raw(exe, mfile, nfile)
        tm_c, aln_len, core_usal = tm_line(out)
        pairs = usalign_pairs(out)
        m_cas = [r["CA"].get_coord() for r in to_biopython(load_structure(mfile).analysis_structure, "x")[0][m_id] if "CA" in r]
        n_cas = [r["CA"].get_coord() for r in to_biopython(load_structure(nfile).analysis_structure, "y")[0][n_id] if "CA" in r]
        Pu = np.array([m_cas[i] for i, _ in pairs]); Qu = np.array([n_cas[j] for _, j in pairs])
        core_ours = fit_rmsd(Pu, Qu)
        cp = usalign_raw(exe, mfile, nfile, "-mm", "3")
        tm_cp = tm_line(cp)[0]
        per_chain.append((m_id, n_id, tm_c, full, pr, aln_len, core_usal, core_ours, len(pairs), fit_rmsd(Pb, Qb), len(Pb), fit_rmsd(Ph, Qh), len(Ph), tm_cp))
        for key, (A, B) in (("full", (P, Q)), ("bb", (Pb, Qb)), ("heavy", (Ph, Qh))):
            rows_all[key][0].append(A); rows_all[key][1].append(B)

    print("\n=== 2. RMSD flavours per chain (A) ===")
    print("pair   TM     full-CA(n)        PyMOL-pruned CA (kept)     USalign core: reported | re-fit(n)   backbone N/CA/C/O(n)   heavy-atom(n)   TM -mm3(CP)")
    for (m_id, n_id, tm_c, full, pr, aln_len, core_usal, core_ours, npairs, bb, nbb, hv, nhv, tm_cp) in per_chain:
        print(f"{m_id}->{n_id}  {tm_c:.3f}  {full:6.2f} ({pr.total:4d})   {pr.rmsd:6.2f} ({pr.retained}/{pr.total}={pr.fraction:5.1%}, {pr.cycles} cyc)   {core_usal:5.2f} | {core_ours:5.2f} ({npairs})      {bb:6.2f} ({nbb:5d})        {hv:6.2f} ({nhv:5d})   {tm_cp:.3f}")
    P = np.vstack(rows_all["full"][0]); Q = np.vstack(rows_all["full"][1])
    pr = sp.iterative_pruned_fit(P, Q)
    print(f"COMPLEX  TM {tm.complex_tm:.3f} | full CA {fit_rmsd(P, Q):.2f} ({len(P)}) | PyMOL-pruned {pr.rmsd:.2f} ({pr.retained}/{pr.total}={pr.fraction:.1%}) | "
          f"backbone {fit_rmsd(np.vstack(rows_all['bb'][0]), np.vstack(rows_all['bb'][1])):.2f} | heavy {fit_rmsd(np.vstack(rows_all['heavy'][0]), np.vstack(rows_all['heavy'][1])):.2f}")

    print("\n=== 3. topology ===")
    for c in nb:
        print(f"native {c.id} breaks (CA-CA > 4.2 A): {chain_breaks(c)}")
    for c in mb:
        br = chain_breaks(c)
        print(f"model  {c.id} breaks: {br if br else 'none (continuous)'}")
    ss_n = compute_secondary_structure_5state(nat.analysis_structure)
    ss_m = compute_secondary_structure_5state(mod.analysis_structure)

    def ss_of(table, chain, res):
        return next((v for (ch, num, ic), v in table.items() if ch == chain and num == res.id[1] and ic.strip() == res.id[2].strip()), "?")

    def coarse(s):
        return "H" if s in "HGI" else ("E" if s in "EB" else "C")

    for m_id, n_id in usal_map:
        cm, cn = _aligned_ca_pairs(mb[m_id], nb[n_id])
        agree = np.mean([coarse(ss_of(ss_m, m_id, a.get_parent())) == coarse(ss_of(ss_n, n_id, b.get_parent())) for a, b in zip(cm, cn)])
        print(f"secondary structure agreement {m_id}->{n_id} (H/E/C over aligned pairs): {agree:.1%}")

    # Domain-swap check: which partner chain does each segment touch (CA-CA < 8 A), native vs model
    segs = {"N-term 1-30": (1, 30), "core 31-196": (31, 196), "hinge 197-216": (197, 216), "mid 217-328": (217, 328), "C-term 329+": (329, 10000)}

    def partners(model, chain_id, lo, hi, offset_fn):
        mine = [r["CA"].get_coord() for r in model[chain_id] if "CA" in r and lo <= offset_fn(r) <= hi]
        res = {}
        if not mine:
            return res
        A = np.array(mine)
        for other in model:
            if other.id == chain_id:
                continue
            B = np.array([r["CA"].get_coord() for r in other if "CA" in r])
            d = np.linalg.norm(A[:, None, :] - B[None, :, :], axis=2)
            n = int((d < 8.0).any(axis=1).sum())
            if n:
                res[other.id] = n
        return res

    inv = {n: m for m, n in usal_map}
    # Model numbering follows the full sequence; map native numbers onto model numbering via pairs.
    for n_id in [c.id for c in nb][:1]:
        m_id = inv[n_id]
        cm, cn = _aligned_ca_pairs(mb[m_id], nb[n_id])
        n2m = {b.get_parent().id[1]: a.get_parent().id[1] for a, b in zip(cm, cn)}
        print(f"\ninter-chain contacts per segment (model numbering), native chain {n_id} vs mapped model chain {m_id}:")
        for label, (lo, hi) in segs.items():
            pn = partners(nb, n_id, lo, hi, lambda r: n2m.get(r.id[1], -1))
            pm = partners(mb, m_id, lo, hi, lambda r: r.id[1])
            pm_named = {dict(usal_map).get(k, k): v for k, v in pm.items()}  # model partner -> its native label
            print(f"   {label:14s} native partners {pn}   model partners (as native labels) {pm_named}")
    print(f"\nwork dir: {work}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
