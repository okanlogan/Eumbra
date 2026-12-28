"""Derived structure pairs for the C-alpha lDDT and chain mapping checks, built only from the official wwPDB panel.

These are 94 of the 143 lDDT cases of P1.6 and 61 of the 104 mapping cases of P1.7. The others need regression copies or
AlphaFold pairs that are not public. Every step is seeded, and the coordinate arithmetic is plain IEEE double precision
without BLAS, so that each platform writes the same files, byte for byte. science.py records their SHA-256 to prove it.
gemmi writes nine significant digits, so even the last bit of a rotation can show up in a file.
"""
import math
import string

import gemmi
import numpy as np

NAMES = [*string.ascii_uppercase, *string.ascii_lowercase, *(a + b for a in "XYZ" for b in string.ascii_uppercase)]


def _rotation(rng):
    q = [float(v) for v in rng.normal(size=4)]
    norm = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])  # np.linalg.norm rounds differently per platform
    w, x, y, z = (v / norm for v in q)
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def _translation(rng):
    return [-60.0 + 120.0 * float(v) for v in rng.random(3)]  # rng.uniform(-60, 60, 3), but never with a fused multiply-add


def _write(st, path):
    path.write_bytes(st.make_mmcif_document().as_string().encode())  # write_file would end lines with CRLF on Windows
    return path


def _move(chain, R, t, rng=None, sigma=0.0):
    R, t = [[float(v) for v in row] for row in R], [float(v) for v in t]
    for r in chain:
        for a in r:
            p = a.pos.tolist()
            if sigma:
                p = [u + float(e) for u, e in zip(p, rng.normal(0, sigma, 3))]
            a.pos = gemmi.Position(*(row[0] * p[0] + row[1] * p[1] + row[2] * p[2] + s for row, s in zip(R, t)))


def _has_ca(chain, least=1):
    return sum(a.name == "CA" and a.element.name == "C" for r in chain for a in r) >= least


def lddt_cases(code, full, folder):
    """The model is the native, moved and with noise, missing residues or missing chains; 1D3Z also gives its NMR models."""
    st = full.clone()
    del st[1:]
    st.merge_chain_parts()
    seed = int.from_bytes(code.encode(), "big") % 10**6

    def write(s, name):
        return _write(s, folder / f"{code}.{name}.cif")

    def transformed(rng, sigma):
        new, R, t = st.clone(), _rotation(rng), _translation(rng)
        for ch in new[0]:
            _move(ch, R, t, rng, sigma)
        return new

    native = write(st, "native")
    prot = [c.name for c in st[0] if _has_ca(c)]
    if not prot:
        yield f"{code}/rigid", native, write(transformed(np.random.default_rng(seed), 0), "rigid"), [(c.name, c.name) for c in st[0]]
        return
    for kind, sigma in (("rigid", 0.0), ("noise0.3", 0.3), ("noise1", 1.0), ("missing", 0.5), ("chain", 0.5)):
        if kind == "chain" and len(prot) < 2:
            continue
        rng = np.random.default_rng([seed, len(kind)])
        model, keep = transformed(rng, sigma), prot
        if kind == "missing":  # three segments of 4-12 residues and the last tenth of each protein chain
            for ch in model[0]:
                if ch.name in prot and len(ch) > 40:
                    drop = set(range(int(0.9 * len(ch)), len(ch)))
                    for start in rng.integers(0, len(ch), 3):
                        drop |= set(range(start, min(len(ch), start + int(rng.integers(4, 13)))))
                    for i in sorted(drop, reverse=True):
                        del ch[i]
        if kind == "chain":
            keep = prot[: -max(1, len(prot) // 4)]
            for name in prot[len(keep):]:
                model[0].remove_chain(name)
        yield f"{code}/{kind}", native, write(model, kind), [(c, c) for c in keep]
    if code == "1D3Z":
        first = full.clone()
        del first[1:]
        native = write(first, "model1")
        for k in range(1, len(full)):
            other = full.clone()
            for m in reversed(range(len(other))):
                if m != k:
                    del other[m]
            yield f"{code}/model{k + 1}", native, write(other, f"model{k + 1}"), [("A", "A")]


def protein(path):
    st = gemmi.read_structure(str(path))
    del st[1:]
    st.remove_ligands_and_waters()
    for name in [c.name for c in st[0] if not _has_ca(c, 3)]:
        st[0].remove_chain(name)
    return st


def mapping_cases(code, native_path, foreign, folder):
    """Renamed chains in another order with 0.5 A noise, then with missing, extra, misplaced or unrelated chains.

    `foreign` is the ubiquitin chain that replaces one subunit. The last value is the true partner of each model chain.
    """
    st = protein(native_path)
    names = [c.name for c in st[0]]
    if len(names) < 2:
        return
    seed = int.from_bytes(code.encode(), "big") % 10**6

    def write(s, name):
        s.setup_entities()
        s.assign_label_seq_id()
        return _write(s, folder / f"{code}.{name}.cif")

    def centre(chain):
        return np.mean([a.pos.tolist() for r in chain for a in r], axis=0)

    def build(kept, labels, rng, displaced=None):
        new, R, t = st.clone(), _rotation(rng), _translation(rng)
        for name in names:
            new[0].remove_chain(name)
        for name in rng.permutation(kept):
            c = st[0][str(name)].clone()
            if name == displaced:  # 180 degrees around its own centre and 25 A away: a wrong quaternary structure
                Q, m = np.diag([-1.0, -1.0, 1.0]), centre(c)
                _move(c, Q, m - np.array([-m[0], -m[1], m[2]]) + np.array([25.0, 0, 0]))
            _move(c, R, t, rng, 0.5)
            c.name = labels[str(name)]
            new[0].add_chain(c)
        return new

    for k, kind in enumerate(("permuted", "missing", "extra", "misplaced", "unrelated")):
        rng = np.random.default_rng([seed, k])
        if kind in ("missing", "extra") and len(names) < 3:
            continue
        labels = dict(zip(names, (NAMES[i] for i in rng.permutation(len(names)))))
        drop = [str(x) for x in rng.choice(names, max(1, len(names) // 4), replace=False)] if kind in ("missing", "extra") else []
        kept = [n for n in names if n not in drop]
        model = build(kept if kind == "missing" else names, labels, rng, str(rng.choice(names)) if kind == "misplaced" else None)
        native = st.clone()
        if kind == "extra":
            for n in drop:
                native[0].remove_chain(n)
        if kind == "unrelated":
            gone = str(rng.choice(names))
            kept = [n for n in names if n != gone]
            other, old = foreign.clone(), next(c for c in model[0] if c.name == labels[gone])
            _move(other, np.eye(3), centre(old) - centre(other), rng, 0.5)
            other.name = labels[gone]
            model[0].remove_chain(labels[gone])
            model[0].add_chain(other)
        yield f"{code}/{kind}", write(native, f"{kind}.map_native"), write(model, f"{kind}.map_model"), {labels[n]: n for n in kept}
