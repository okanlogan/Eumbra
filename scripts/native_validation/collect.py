"""Combine the results of several platforms: python scripts/native_validation/collect.py <folder with native-*/> <output folder>

Writes platform_matrix.json, scientific_comparison.csv, packaging_validation.json and SUMMARY.md, and compares every
platform with macOS ARM64 (or with Linux if there is no macOS result). The full lists are compared as well, so a changed
identity hash can be traced to the single residue or contact. A platform without results counts as not run, never as passed.
"""
import csv
import gzip
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare  # noqa: E402

TARGETS = ("win-x64", "linux-x64", "macos-arm64")
STEPS = ("platform", "tools", "data", "science", "frontend", "pytest", "stress", "package")


def load(folder, name):
    path = folder / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else dict(status="not_run", details={})


def collect(source, out):
    out.mkdir(parents=True, exist_ok=True)
    matrix, package, values, details = {}, {}, {}, {}
    for target in TARGETS:
        folder = source / f"native-{target}"
        steps = {s: load(folder, s) for s in STEPS}
        matrix[target] = dict(environment=steps["platform"]["details"], steps={k: dict(status=v["status"], seconds=v.get("seconds"), error=v.get("error")) for k, v in steps.items()},
                              tools=steps["tools"]["details"], pytest=steps["pytest"]["details"])
        package[target] = dict(status=steps["package"]["status"], error=steps["package"].get("error"), checks=steps["package"]["details"])
        science = folder / "science_values.json"
        if science.is_file():
            data = json.loads(science.read_text(encoding="utf-8"))
            values[target] = data["values"]
            matrix[target]["science"] = data["meta"]
            with gzip.open(folder / "science_details.json.gz", "rt", encoding="utf-8") as fh:
                details[target] = json.load(fh)
    base = next((t for t in ("macos-arm64", "linux-x64") if t in values), None)
    comparisons, ok = {}, bool(base) and len(values) == len(TARGETS)
    if base:
        table = {}
        for target in values:
            if target == base:
                continue
            rows = compare.compare(values[base], values[target])
            lists = compare.compare_details(details[base], details[target])
            comparisons[f"{target} against {base}"] = dict(compare.summary(rows), different=[list(r) for r in compare.failures(rows)][:200],
                                                           lists={k: v for k, v in lists.items() if v["only_reference_count"] or v["only_candidate_count"]},
                                                           largest_list_change={n: max((v["largest_value_change"] for k, v in lists.items() if k.endswith("/" + n)), default=0.0) for n in sorted({k.split("/")[-1] for k in lists})})
            ok = ok and comparisons[f"{target} against {base}"]["ok"]
            for r in rows:
                table.setdefault(r[0], {})[target] = r
        others = [t for t in values if t != base]
        with open(out / "scientific_comparison.csv", "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(["case", "quantity", "class", "tolerance", base, *(c for t in others for c in (t, f"{t} difference", f"{t} status"))])
            for key, found in table.items() if others else ((k, {}) for k in values[base]):
                case, _, quantity = key.rpartition("/")
                first = next(iter(found.values()), None)
                kind, _, limit, _ = compare.judge(key, values[base].get(key), values[base].get(key))
                writer.writerow([case, quantity, first[1] if first else kind, first[5] if first else limit, values[base].get(key),
                                 *(c for t in others for c in ((found[t][3], found[t][4], found[t][6]) if t in found else ("", "", "not compared")))])
    ok = ok and all(s["status"] == "passed" for m in matrix.values() for s in m["steps"].values())
    write = lambda name, data: (out / name).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")  # noqa: E731
    write("platform_matrix.json", dict(ok=ok, base=base, platforms=matrix, comparisons=comparisons))
    write("packaging_validation.json", package)
    lines = ["## Native validation", "", "| Step | " + " | ".join(TARGETS) + " |", "|---" * (len(TARGETS) + 1) + "|"]
    lines += [f"| {s} | " + " | ".join(matrix[t]["steps"][s]["status"] for t in TARGETS) + " |" for s in STEPS]
    for name, c in comparisons.items():
        lines += ["", f"**{name}**: {c['values']} values, {c.get('identical', 0)} identical, {c.get('within_tolerance', 0)} within tolerance, {len(c['different'])} different"]
        lines += [f"- {r[0]}: {r[2]} / {r[3]}" for r in c["different"][:20]]
    if not base:
        lines += ["", "No scientific results were found."]
    (out / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return ok


if __name__ == "__main__":
    good = collect(Path(sys.argv[1]), Path(sys.argv[2]))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write((Path(sys.argv[2]) / "SUMMARY.md").read_text(encoding="utf-8"))
    sys.exit(0 if good else 1)
