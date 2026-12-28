"""Compare the scientific results of two platforms.

    python scripts/native_validation/compare.py <reference.json> <results.json> [--csv out.csv]

A results file is flat: "1UBQ/hbonds.count" -> value. Text, booleans, None and integers (counts, categories, chain maps,
conserved lDDT distances, SHA-256 of identity lists) must be identical. Floating-point numbers may differ by the
tolerance of their quantity, because compilers and processors round the last digits differently (FMA on ARM64, -ffast-math
in USalign). A float without a rule fails: a new quantity needs a deliberate tolerance.
"""
import argparse
import csv
import fnmatch
import json
import math
import sys
from pathlib import Path

# (pattern of the quantity after the case name, absolute tolerance, relative tolerance, reason)
TOLERANCES = [
    ("integrity.roundtrip_max", 1e-9, 0, "maximum coordinate change of a file round trip, Å"),
    ("integrity.*", 1e-6, 0, "summary of input values"),
    ("rama.*_pct", 1e-9, 0, "ratio of integers, %"),
    ("rama.*", 1e-6, 0, "torsion angles (degrees) and contour values"),
    ("hbonds.*", 1e-6, 0, "distances, Å"),
    ("saltbridges.*", 1e-6, 0, "distances, Å"),
    ("clashes.*", 1e-6, 0, "distances and overlaps, Å"),
    ("clashscore.score", 1e-9, 0, "ratio of integers"),
    ("clashscore.*", 1.01e-3, 0, "Reduce and Probe write three decimals, Å"),
    ("sasa.*", 0.011, 0, "rounded to 0.01 Å²"),
    ("contacts.*", 1e-6, 0, "Cα distances, Å"),
    ("mass.total", 1e-3, 0, "rounded to 0.0001 Da"),
    ("mass.center*", 2e-4, 0, "rounded to 0.0001 Å"),
    ("mass.rg", 2e-3, 0, "rounded to 0.001 Å"),
    ("mass.moment*", 2e-3, 1e-9, "rounded to 0.0001 Da·Å²"),
    ("lddt.*", 1e-12, 0, "ratio of integers"),
    ("mapping.rmsd", 2e-5, 0, "Å; same limit as the P1.7 Windows check"),
    ("mapping.lddt", 1e-12, 0, "ratio of integers"),
    ("usalign.tm*", 1.01e-4, 0, "USalign writes four to five decimals"),
    ("usalign.rmsd", 2e-5, 0, "Å"),
    ("export.*", 1.01e-3, 0, "coordinates with three decimals, Å"),
    ("plddt.*", 1e-6, 0, "mean of input values"),
]


def rule(key):
    quantity = key.split("/")[-1]
    return next((r for r in TOLERANCES if fnmatch.fnmatchcase(quantity, r[0])), None)


def judge(key, want, got):
    """(class, difference or None, tolerance, status) with status identical, within_tolerance or DIFFERENT."""
    if isinstance(want, float) or isinstance(got, float):
        if type(want) is not type(got):
            return "tolerance", None, None, "DIFFERENT"
        found = rule(key)
        if not found:
            return "tolerance", got - want, None, "DIFFERENT"
        limit = max(found[1], found[2] * abs(want))
        if want == got:
            return "tolerance", 0.0, limit, "identical"
        diff = got - want
        ok = math.isfinite(diff) and abs(diff) <= limit
        return "tolerance", diff, limit, "within_tolerance" if ok else "DIFFERENT"
    same = type(want) is type(got) and want == got
    return "exact", None, 0, "identical" if same else "DIFFERENT"


def compare(reference, candidate, partial=False):
    """Rows (key, class, reference, candidate, difference, tolerance, status). `partial`: candidate covers a subset."""
    rows = []
    for key in [*reference, *(k for k in candidate if k not in reference)]:
        if key not in candidate:
            if not partial:
                rows.append((key, "", reference[key], None, None, None, "MISSING"))
        elif key not in reference:
            rows.append((key, "", None, candidate[key], None, None, "UNEXPECTED"))
        else:
            kind, diff, limit, status = judge(key, reference[key], candidate[key])
            rows.append((key, kind, reference[key], candidate[key], diff, limit, status))
    return rows


def failures(rows):
    return [r for r in rows if r[-1] not in ("identical", "within_tolerance")]


def summary(rows):
    counts = {}
    for r in rows:
        counts[r[-1]] = counts.get(r[-1], 0) + 1
    worst = {}
    for key, kind, _, _, diff, limit, _ in rows:
        if kind == "tolerance" and diff:
            group = key.split("/")[-1].split(".")[0]
            if abs(diff) > abs(worst.get(group, (0,))[0]):
                worst[group] = (diff, limit, key)
    return dict(values=len(rows), **counts, ok=bool(rows) and not failures(rows),
                largest_difference={g: dict(difference=d, tolerance=t, value=k) for g, (d, t, k) in worst.items()})


def compare_details(reference, candidate):
    """Differences between the full lists of two platforms: entries that only one has, and the largest value change."""
    out = {}
    for key in sorted(set(reference) & set(candidate)):
        a, b = (dict((json.dumps(e[0]), e[1:]) for e in d[key]) for d in (reference, candidate))
        change = max((abs(x - y) for k in a.keys() & b.keys() for x, y in zip(a[k], b[k]) if x is not None and y is not None), default=0.0)
        only_a, only_b = sorted(a.keys() - b.keys()), sorted(b.keys() - a.keys())
        out[key] = dict(entries=len(a), only_reference=only_a[:20], only_candidate=only_b[:20],
                        only_reference_count=len(only_a), only_candidate_count=len(only_b), largest_value_change=change)
    return out


def write_csv(path, rows, names=("reference", "candidate")):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["case", "quantity", "class", *names, "difference", "tolerance", "status"])
        for key, kind, want, got, diff, limit, status in rows:
            case, _, quantity = key.rpartition("/")
            writer.writerow([case, quantity, kind, want, got, "" if diff is None else f"{diff:.3g}", "" if limit is None else limit, status])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("reference", type=Path)
    ap.add_argument("candidate", type=Path)
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--partial", action="store_true", help="the candidate covers only some of the cases")
    args = ap.parse_args()
    a, b = (json.loads(p.read_text(encoding="utf-8")) for p in (args.reference, args.candidate))
    rows = compare(a["values"], b["values"], args.partial)
    if args.csv:
        write_csv(args.csv, rows)
    report = summary(rows)
    print(json.dumps(report, indent=1, ensure_ascii=False))
    for r in failures(rows)[:50]:
        print(r[-1], r[0], "reference", r[2], "candidate", r[3])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
