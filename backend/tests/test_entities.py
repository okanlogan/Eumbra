"""Full sequences, label numbers, glycans and annotations through opening, editing, saving and reopening."""

from collections import Counter, defaultdict
from math import cos, radians, sin

import gemmi
import pytest

from backend.core import secondary_structure as ss
from backend.core.editor import EditorSessionStore
from backend.core.structure_io import load_structure_bytes, prepare_mmcif
from backend.engines import dssp

NATIVE = dssp.resolve_dssp()
needs_mkdssp = pytest.mark.skipif(NATIVE.executable is None, reason="mkdssp is not installed")

ONE = "MKTAYIAKQRGSDEVLNFWHPCQISEAGRLKTYV"  # entity 1, 34 residues
TWO = "GSHMAEELKRLAEKAG"  # entity 2, 16 residues
THREE = {"A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS", "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS",
         "I": "ILE", "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO", "S": "SER", "T": "THR", "W": "TRP",
         "Y": "TYR", "V": "VAL"}
SEQUENCES = {"1": [THREE[c] for c in ONE], "2": [THREE[c] for c in TWO]}
# label chain -> author chain, entity, modelled label numbers
POLYMERS = {
    "A": ("A", "1", [*range(3, 15), *range(22, 33)]),  # 15-21 are not modelled
    "B": ("H", "1", [*range(1, 11), *range(14, 30)]),  # another gap in the other copy
    "C": ("L", "2", [*range(4, 17)]),
}


def _number(label: str, n: int) -> tuple[int, str]:
    """Author numbers differ from label numbers; the second copy has insertion codes 52, 52A, 52B."""
    if label == "A":
        return n + 100, "?"
    if label == "B":
        return (52, "?AB"[n - 5]) if 5 <= n <= 7 else (n + 47 if n < 5 else n + 45, "?")
    return n - 3, "?"


def official_cif() -> str:
    """A small deposit-like file: two copies of one protein, a second protein, a glycan, an ion and waters."""
    rows, serial = [], 0

    def atom(group, name, element, comp, asym, entity, label, pos, auth, icode, chain):
        nonlocal serial
        serial += 1
        x, y, z = pos
        rows.append(f"{group} {serial} {element} {name} . {comp} {asym} {entity} {label} {icode} "
                    f"{x:.3f} {y:.3f} {z:.3f} 1.00 20.00 {auth} {chain} 1")

    for index, (asym, (chain, entity, numbers)) in enumerate(POLYMERS.items()):
        for n in numbers:
            auth, icode = _number(asym, n)
            for name, radius, phase, rise in (("N", 1.55, -27.9, -0.87), ("CA", 2.28, 0.0, 0.0), ("C", 1.68, 26.2, 1.11), ("O", 2.03, 20.0, 2.30)):
                angle = radians(100 * n + phase)
                atom("ATOM", name, name[0], SEQUENCES[entity][n - 1], asym, entity, n,
                     (40 * index + radius * cos(angle), radius * sin(angle), 1.5 * n + rise), auth, icode, chain)
    for n, comp in enumerate(("NAG", "NAG", "BMA"), 1):
        for k, name in enumerate(("C1", "C2", "O4")):
            atom("HETATM", name, name[0], comp, "D", "3", ".", (20 + 5 * n, 15 + 1.4 * k, 10), n, "?", "G")
    atom("HETATM", "CA", "CA", "CA", "E", "4", ".", (10, 10, 10), 301, "?", "A")
    atom("HETATM", "O", "O", "HOH", "F", "5", ".", (12, 12, 12), 401, "?", "A")
    atom("HETATM", "O", "O", "HOH", "G", "5", ".", (52, 12, 12), 401, "?", "H")
    poly = "".join(f"{e} {i} {name} n\n" for e, seq in SEQUENCES.items() for i, name in enumerate(seq, 1))
    asyms = "".join(f"{a} {e}\n" for a, (_, e, _) in POLYMERS.items()) + "D 3\nE 4\nF 5\nG 5\n"
    return (
        "data_TEST\n_entry.id TEST\nloop_\n_entity.id\n_entity.type\n1 polymer\n2 polymer\n3 branched\n4 non-polymer\n5 water\n"
        "loop_\n_entity_poly.entity_id\n_entity_poly.type\n1 'polypeptide(L)'\n2 'polypeptide(L)'\n"
        "loop_\n_entity_poly_seq.entity_id\n_entity_poly_seq.num\n_entity_poly_seq.mon_id\n_entity_poly_seq.hetero\n" + poly +
        "loop_\n_struct_asym.id\n_struct_asym.entity_id\n" + asyms +
        "loop_\n_pdbx_struct_assembly.id\n_pdbx_struct_assembly.details\n_pdbx_struct_assembly.method_details\n"
        "_pdbx_struct_assembly.oligomeric_details\n_pdbx_struct_assembly.oligomeric_count\n"
        "1 author_defined_assembly ? monomeric 1\n2 author_defined_assembly ? dimeric 2\n"
        "loop_\n_pdbx_struct_assembly_gen.assembly_id\n_pdbx_struct_assembly_gen.oper_expression\n"
        "_pdbx_struct_assembly_gen.asym_id_list\n1 1 A,E,F\n2 1 B,C,D,G\n"
        "loop_\n_pdbx_struct_oper_list.id\n_pdbx_struct_oper_list.type\n" + "".join(
            f"_pdbx_struct_oper_list.matrix[{i}][{j}]\n" for i in (1, 2, 3) for j in (1, 2, 3)) + "".join(
            f"_pdbx_struct_oper_list.vector[{i}]\n" for i in (1, 2, 3)) + "1 'identity operation' 1 0 0 0 1 0 0 0 1 0 0 0\n"
        "loop_\n_atom_site.group_PDB\n_atom_site.id\n_atom_site.type_symbol\n_atom_site.label_atom_id\n_atom_site.label_alt_id\n"
        "_atom_site.label_comp_id\n_atom_site.label_asym_id\n_atom_site.label_entity_id\n_atom_site.label_seq_id\n"
        "_atom_site.pdbx_PDB_ins_code\n_atom_site.Cartn_x\n_atom_site.Cartn_y\n_atom_site.Cartn_z\n_atom_site.occupancy\n"
        "_atom_site.B_iso_or_equiv\n_atom_site.auth_seq_id\n_atom_site.auth_asym_id\n_atom_site.pdbx_PDB_model_num\n"
        + "\n".join(rows) + "\n#\n"
    )


TEXT = gemmi.cif.as_string


def sites(text: str) -> list[dict]:
    block = gemmi.cif.read_string(text).sole_block()
    tags = ["label_asym_id", "label_entity_id", "label_seq_id", "label_comp_id", "auth_asym_id", "auth_seq_id",
            "pdbx_PDB_ins_code", "label_atom_id", "Cartn_x", "Cartn_y", "Cartn_z"]
    rows = [dict(zip(tags, map(TEXT, row))) for row in block.find("_atom_site.", tags)]
    return [{k: float(v) if k.startswith("Cartn") else v for k, v in row.items()} for row in rows]


def identities(text: str) -> list[tuple]:
    """All names and coordinates; the order of the rows follows the author chains and carries no meaning."""
    return sorted(tuple(r.values()) for r in sites(text))


def sequences(text: str) -> dict[str, list[str]]:
    out = defaultdict(list)
    for entity, name in gemmi.cif.read_string(text).sole_block().find("_entity_poly_seq.", ["entity_id", "mon_id"]):
        out[TEXT(entity)].append(name)
    return dict(out)


def chain_sequences(text: str) -> dict[str, list[str]]:
    """Author chain -> full sequence of its polymer."""
    full = sequences(text)
    return {r["auth_asym_id"]: full[r["label_entity_id"]] for r in sites(text) if r["label_entity_id"] in full}


def coordinates(text: str) -> dict[tuple, tuple]:
    return {(r["auth_asym_id"], r["auth_seq_id"], r["pdbx_PDB_ins_code"], r["label_comp_id"], r["label_atom_id"]):
            (r["Cartn_x"], r["Cartn_y"], r["Cartn_z"]) for r in sites(text)}


def check_identities(text: str) -> None:
    """Everything mkdssp and other mmCIF readers rely on must agree with the atoms."""
    block = gemmi.cif.read_string(text).sole_block()
    rows, full = sites(text), sequences(text)
    types = {TEXT(r[0]): TEXT(r[1]) for r in block.find("_entity.", ["id", "type"])}
    asyms = {TEXT(r[0]): TEXT(r[1]) for r in block.find("_struct_asym.", ["id", "entity_id"])}
    assert set(asyms) == {r["label_asym_id"] for r in rows}
    assert set(types) == {r["label_entity_id"] for r in rows}
    assemblies = [set(TEXT(r[0]).split(",")) for r in block.find("_pdbx_struct_assembly_gen.", ["asym_id_list"])]
    assert all(a and a <= set(asyms) for a in assemblies), assemblies
    chains, residues, labels, comps = defaultdict(set), {}, {}, defaultdict(set)
    for r in rows:
        asym, entity, seq = r["label_asym_id"], r["label_entity_id"], r["label_seq_id"]
        assert asyms[asym] == entity
        chains[asym].add(r["auth_asym_id"])
        comps[entity].add(r["label_comp_id"])
        author = (r["auth_asym_id"], r["auth_seq_id"], r["pdbx_PDB_ins_code"])
        if types[entity] == "polymer":
            assert 1 <= int(seq) <= len(full[entity]), f"{author}: number {seq} of {len(full[entity])}"
            assert full[entity][int(seq) - 1] == r["label_comp_id"], author
            assert residues.setdefault((asym, seq), author) == author
            assert labels.setdefault(author, (asym, seq)) == (asym, seq)
        else:
            assert seq == ""
    assert all(len(c) == 1 for c in chains.values()), chains
    assert all(len(comps[e]) == 1 for e, kind in types.items() if kind == "non-polymer"), comps
    polymer_asyms = Counter(next(iter(chains[a])) for a, e in asyms.items() if types[e] == "polymer")
    assert all(n == 1 for n in polymer_asyms.values()), polymer_asyms


@pytest.fixture
def store():
    ss._cache.clear()
    yield EditorSessionStore()
    ss._cache.clear()


def cif(store, sid: str) -> str:
    return store.export_bytes(sid, "cif")[0].decode()


def opened(store, text: str | None = None, name: str = "test.cif") -> str:
    return store.open_upload(name, (text or official_cif()).encode())["session_id"]


def pick(chain: str, numbers, icode: str = "") -> list[dict]:
    return [{"chain": chain, "seq": n, "icode": icode} for n in numbers]


def native(store, sid: str) -> dict:
    result = ss.annotate_secondary_structure(store._sessions[sid].structure, NATIVE)
    assert result.method["status"] == "assigned", result.method
    return result.assignments


def official_dssp(text: str, tmp_path) -> dict:
    """mkdssp on the file itself, without any Eumbra conversion."""
    source, target = tmp_path / "official.cif", tmp_path / "official.dssp.cif"
    source.write_text(text, encoding="utf-8")
    process = dssp._run(NATIVE, ["--output-format=mmcif", "--min-pp-stretch=3", str(source), str(target)], 60)
    assert process.returncode == 0, process.stderr
    keys = {(r["label_asym_id"], r["label_seq_id"]): (r["auth_asym_id"], int(r["auth_seq_id"]), r["pdbx_PDB_ins_code"])
            for r in sites(text)}
    table = gemmi.cif.read_file(str(target)).sole_block().find(
        "_dssp_struct_summary.", ["label_asym_id", "label_seq_id", "secondary_structure"])
    return {keys[TEXT(a), TEXT(n)]: "C" if code == "." else code for a, n, code in table}


# --- opening -----------------------------------------------------------------------------------------------------------

def test_the_test_file_is_consistent():
    check_identities(official_cif())


def test_opening_keeps_the_sequence_numbers_and_glycan_of_the_file(store):
    text = cif(store, opened(store))
    check_identities(text)
    assert sequences(text) == SEQUENCES
    assert identities(text) == identities(official_cif())


@pytest.mark.parametrize("ter", [True, False])
def test_pdb_with_seqres_keeps_the_full_sequence(store, ter):
    pdb = load_structure_bytes(official_cif().encode(), "test.cif").gemmi_structure.make_pdb_string()
    pdb = "\n".join(line for line in pdb.splitlines() if ter or not line.startswith("TER"))
    assert "SEQRES" in pdb
    text = cif(store, opened(store, pdb, "test.pdb"))
    check_identities(text)
    assert chain_sequences(text) == {"A": SEQUENCES["1"], "H": SEQUENCES["1"], "L": SEQUENCES["2"]}
    numbers = {(r["auth_asym_id"], r["auth_seq_id"], r["pdbx_PDB_ins_code"]): r["label_seq_id"] for r in sites(text)}
    expected = {(r["auth_asym_id"], r["auth_seq_id"], r["pdbx_PDB_ins_code"]): r["label_seq_id"] for r in sites(official_cif())}
    assert numbers == expected


def test_pdb_without_seqres_is_numbered_by_its_residues(store):
    pdb = "\n".join(line for line in load_structure_bytes(official_cif().encode(), "test.cif").gemmi_structure
                    .make_pdb_string().splitlines() if not line.startswith("SEQRES"))
    text = cif(store, opened(store, pdb, "test.pdb"))
    check_identities(text)
    assert {c: len(s) for c, s in chain_sequences(text).items()} == {"A": 23, "H": 26, "L": 13}


def test_files_saved_by_earlier_versions_are_repaired(store):
    """They hold a sequence of the modelled residues only, but label numbers of the full sequence."""
    old = gemmi.cif.read_string(official_cif())
    block = old.sole_block()
    seen = {"1": POLYMERS["A"][2], "2": POLYMERS["C"][2]}
    loop = block.init_loop("_entity_poly_seq.", ["entity_id", "num", "mon_id", "hetero"])
    for entity, numbers in seen.items():
        for i, n in enumerate(numbers, 1):
            loop.add_row([entity, str(i), SEQUENCES[entity][n - 1], "n"])
    with pytest.raises(AssertionError):
        check_identities(old.as_string())
    text = cif(store, opened(store, old.as_string()))
    check_identities(text)
    assert coordinates(text) == coordinates(official_cif())


def test_one_nonpolymer_entity_never_holds_several_compounds(store):
    """The glycan of a file that lost its branched type: mkdssp rejects one entity with NAG and BMA."""
    text = cif(store, opened(store, official_cif().replace("3 branched", "3 non-polymer")))
    check_identities(text)


def test_number_of_a_ligand_is_removed(store):
    """Some programs number ligands as if they belonged to a sequence."""
    text = official_cif().replace(" CA . CA E 4 . ", " CA . CA E 4 1 ")
    assert text != official_cif()
    assert identities(cif(store, opened(store, text))) == identities(official_cif())


def test_numbers_out_of_order_are_repaired(store):
    """Alanines 4 and 7 of chain A with exchanged numbers: each name fits the sequence, the order does not."""
    text = official_cif()
    for old, new in ((" ALA A 1 4 ", " ALA A 1 x "), (" ALA A 1 7 ", " ALA A 1 4 "), (" ALA A 1 x ", " ALA A 1 7 ")):
        assert text.count(old) == 4
        text = text.replace(old, new)
    assert identities(cif(store, opened(store, text))) == identities(official_cif())


def test_polymer_written_in_two_parts_stays_one_polymer(store):
    """Another author: the ion and the water stand between two parts of chain A."""
    lines = official_cif().splitlines()
    late = [line for line in lines if line.startswith("ATOM") and line.endswith(" A 1") and int(line.split()[8]) > 21]
    assert len(late) == 44
    split = [line for line in lines if line not in late]
    split[-1:-1] = late
    sid = opened(store, "\n".join(split) + "\n")
    assert identities(cif(store, sid)) == identities(official_cif())
    assert len(store._sessions[sid].structure[0]["A"].get_polymer()) == 23  # what every analysis reads


def test_mmcif_conversion_repairs_inconsistent_numbers():
    st = load_structure_bytes(official_cif().encode(), "test.cif").gemmi_structure
    st.entities.clear()
    st.add_entity_types(True)
    st.assign_subchains(force=True)
    st.setup_entities()
    check_identities(prepare_mmcif(st, "x").as_string())


# --- editing -----------------------------------------------------------------------------------------------------------

FULL = {"A": SEQUENCES["1"], "H": SEQUENCES["1"], "L": SEQUENCES["2"]}


def _without(chains) -> dict:
    return {c: s for c, s in FULL.items() if c not in chains}


EDITS = {
    "remove_solvent": (dict(op="remove_solvent"), FULL),
    "remove_hydrogens": (dict(op="remove_hydrogens"), FULL),
    "remove_ligands": (dict(op="remove_ligands"), FULL),
    "keep_standard_aa": (dict(op="keep_standard_aa"), FULL),
    "delete_chain": (dict(op="delete_chains", chains=["A"]), _without("A")),
    "delete_glycan_chain": (dict(op="delete_chains", chains=["G"]), FULL),
    "rename_chain": (dict(op="rename_chain", old_chain="A", new_chain="Zz"), {**_without("A"), "Zz": FULL["A"]}),
    "swap_chains": (dict(op="relabel_chains", mapping={"A": "L", "L": "A"}), {**FULL, "A": FULL["L"], "L": FULL["A"]}),
    "move_into_taken_name": (dict(op="relabel_chains", mapping={"A": "H"}), None),
    "delete_residues": (dict(op="delete_residues", residues=pick("A", range(103, 108))), FULL),
    "delete_inserted_residue": (dict(op="delete_residues", residues=pick("H", [52], "A")), FULL),
    "delete_one_sugar": (dict(op="delete_residues", residues=pick("G", [3])), FULL),
    "split_part_of_a_chain": (dict(op="alter_chain", new_chain="Q", residues=pick("A", range(103, 110))), {**FULL, "Q": FULL["A"]}),
    "split_whole_chain": (dict(op="alter_chain", new_chain="Q", residues=pick("A", [*range(103, 133), 301, 401])), {**_without("A"), "Q": FULL["A"]}),
    "merge_two_proteins": (dict(op="alter_chain", new_chain="A", residues=pick("L", range(1, 14))), None),
    "move_ion": (dict(op="alter_chain", new_chain="H", residues=pick("A", [301])), FULL),
    "move_water": (dict(op="alter_chain", new_chain="L", residues=pick("A", [401])), FULL),
}


@pytest.mark.parametrize("name", EDITS)
def test_edit_leaves_consistent_identities(store, name):
    change, expected = EDITS[name]
    sid = opened(store)
    before = store._sessions[sid].structure.clone()
    store.apply_op(sid, **change)
    text = cif(store, sid)
    check_identities(text)
    if expected is not None:
        assert chain_sequences(text) == expected
    # Coordinates: every remaining atom is one of the atoms from before, and the count fits the edit
    old = Counter(tuple(a.pos.tolist()) for c in before[0] for r in c for a in r)
    new = Counter(tuple(a.pos.tolist()) for c in store._sessions[sid].structure[0] for r in c for a in r)
    assert not new - old
    # Chains that the edit does not name keep every identity
    named = {change.get(k) for k in ("old_chain", "new_chain")} | set(change.get("chains", ())) | {
        r["chain"] for r in change.get("residues", ())} | {c for pair in change.get("mapping", {}).items() for c in pair}
    if name not in ("remove_solvent", "remove_ligands", "keep_standard_aa", "move_into_taken_name"):
        others = [[r for r in identities(x) if r[4] not in named] for x in (official_cif(), text)]
        assert others[0] and others[0] == others[1]
    # Reopening the saved file changes nothing
    again = cif(store, opened(store, text))
    assert identities(again) == identities(text)
    assert sequences(again) == sequences(text)
    # Undo and redo bring the records back as well
    store.undo(sid)
    assert identities(cif(store, sid)) == identities(official_cif())
    assert sequences(cif(store, sid)) == SEQUENCES
    store.redo(sid)
    assert cif(store, sid) == text


def test_assemblies_follow_the_chains(store):
    def assemblies(text):
        return [set(TEXT(r[0]).split(",")) for r in
                gemmi.cif.read_string(text).sole_block().find("_pdbx_struct_assembly_gen.", ["asym_id_list"])]

    sid = opened(store)
    assert assemblies(cif(store, sid)) == [set("AEF"), set("BCDG")]
    store.apply_op(sid, "rename_chain", old_chain="H", new_chain="X")
    assert assemblies(cif(store, sid)) == [set("AEF"), set("BCDG")]  # label names do not change with the author chain
    store.apply_op(sid, "delete_chains", chains=["A"])
    assert assemblies(cif(store, sid)) == [set("BCDG")]


def test_strict_rename_dialog_keeps_sequences(store):
    sid = opened(store)
    store.rename_chains(sid, {"A": "L", "L": "A"})
    text = cif(store, sid)
    check_identities(text)
    assert chain_sequences(text) == {**FULL, "A": FULL["L"], "L": FULL["A"]}


def test_part_moved_away_and_back_restores_the_chain(store):
    sid = opened(store)
    part = range(103, 110)
    store.apply_op(sid, "alter_chain", new_chain="Q", residues=pick("A", part))
    store.apply_op(sid, "alter_chain", new_chain="A", residues=pick("Q", part))
    text = cif(store, sid)
    check_identities(text)
    assert chain_sequences(text) == FULL
    numbers = [int(r["label_seq_id"]) for r in sites(text) if r["auth_asym_id"] == "A" and r["label_seq_id"]]
    assert numbers == sorted(numbers) and set(numbers) == set(POLYMERS["A"][2])


def test_crop_extract_split_and_selected_export(store):
    sid = opened(store)
    chosen = pick("H", range(60, 70)) + pick("G", [1, 2, 3])
    texts = [cif(store, store.crop(sid, chosen)["session_id"]), store.export_bytes(sid, "cif", residues=chosen)[0].decode()]
    extracted = store.extract(sid, chosen)
    texts.append(cif(store, extracted["extracted"]["session_id"]))
    official = coordinates(official_cif())
    for text in texts:
        check_identities(text)
        assert chain_sequences(text) == {"H": SEQUENCES["1"]}
        assert coordinates(text).items() <= official.items()
        types = {TEXT(r[1]) for r in gemmi.cif.read_string(text).sole_block().find("_entity.", ["id", "type"])}
        assert types == {"polymer", "branched"}
    rest = cif(store, sid)
    check_identities(rest)
    assert chain_sequences(rest) == FULL
    assert coordinates(rest) == {k: v for k, v in official.items() if k not in coordinates(texts[-1])}
    parts = {p["name"]: cif(store, p["session_id"]) for p in store.split_chains(opened(store))}
    for name, text in parts.items():
        check_identities(text)
        chain = name.rsplit("_", 1)[1]
        assert chain_sequences(text) == ({chain: FULL[chain]} if chain in FULL else {})


def test_remove_ligands_still_removes_glycans(store):
    sid = opened(store)
    assert store.get_summary(sid)["counts"]["ligands"] == 4  # three sugars and the ion, as before
    store.apply_op(sid, "remove_ligands")
    assert {r["label_comp_id"] for r in sites(cif(store, sid))} - set(THREE.values()) == {"HOH"}


def test_workbench_history_keeps_glycans_and_label_numbers(store):
    """The Workbench restores an undo step from the text it shows, which is PDB and has no place for them."""
    sid = opened(store)
    shown = store.get_summary(sid)
    assert shown["format"] == "pdb"
    store.apply_op(sid, "delete_chains", chains=["A"])
    store.sync_sessions([{k: shown[k] for k in ("session_id", "name", "data", "format", "source_path")} | {"editable": True}])
    text = cif(store, sid)
    assert identities(text) == identities(official_cif())
    assert sequences(text) == SEQUENCES


def test_foreign_history_text_is_read_as_it_is(store):
    sid = opened(store)
    shown = store.get_summary(sid)
    data = shown["data"].replace("SEQRES   1 L   16  GLY SER", "SEQRES   1 L   16  GLY GLY")
    assert data != shown["data"]
    store.sync_sessions([{"session_id": sid, "name": "x", "data": data, "format": "pdb", "editable": True}])
    check_identities(cif(store, sid))
    assert chain_sequences(cif(store, sid))["L"][:2] == ["GLY", "GLY"]


# --- annotations --------------------------------------------------------------------------------------------------------

def annotated() -> str:
    st = load_structure_bytes(official_cif().encode(), "test.cif").gemmi_structure
    lines = st.make_pdb_string().splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith("CRYST1"))
    resn = lambda chain, seq: next(r.name for r in st[0][chain] if r.seqid.num == seq)  # noqa: E731
    lines[at:at] = [
        f"HELIX    1   1 {resn('A', 103)} A  103  {resn('A', 110)} A  110  1                                   8",
        f"HELIX    2   2 {resn('L', 2)} L    2  {resn('L', 9)} L    9  1                                   8",
        f"LINK         O   {resn('A', 104)} A 104                 N   {resn('A', 106)} A 106     1555   1555  2.03",
        f"CISPEP   1 {resn('L', 5)} L    5    {resn('L', 6)} L    6          0         0.00",
    ]
    lines[0:0] = [
        "REMARK 350 BIOMOLECULE: 1",
        "REMARK 350 APPLY THE FOLLOWING TO CHAINS: A, H, L, G",
        "REMARK 350   BIOMT1   1  1.000000  0.000000  0.000000        0.00000",
        "REMARK 350   BIOMT2   1  0.000000  1.000000  0.000000        0.00000",
        "REMARK 350   BIOMT3   1  0.000000  0.000000  1.000000        0.00000",
    ]
    return "\n".join(lines) + "\n"


def annotation_chains(pdb: str) -> dict[str, set]:
    found = defaultdict(set)
    for line in pdb.splitlines():
        if line.startswith("HELIX"):
            found["helix"] |= {line[19], line[31]}
        elif line.startswith("LINK"):
            found["link"] |= {line[21], line[51]}
        elif line.startswith("CISPEP"):
            found["cispep"] |= {line[15], line[29]}
        elif line.startswith("REMARK 350") and "CHAINS:" in line:
            found["assembly"] |= set(line.split("CHAINS:")[1].replace(",", " ").split())
        elif line.startswith("SEQRES"):
            found["seqres"].add(line[11])
    return dict(found)


def test_deleted_chain_leaves_no_annotation_behind(store):
    sid = opened(store, annotated(), "test.pdb")
    start = annotation_chains(store.export_bytes(sid, "pdb")[0].decode())
    assert start == {"helix": {"A", "L"}, "link": {"A"}, "cispep": {"L"}, "assembly": set("AHLG"), "seqres": set("AHL")}
    store.apply_op(sid, "delete_chains", chains=["A"])
    assert annotation_chains(store.export_bytes(sid, "pdb")[0].decode()) == {
        "helix": {"L"}, "cispep": {"L"}, "assembly": set("HLG"), "seqres": set("HL")}


def test_a_chain_never_inherits_the_helix_of_a_deleted_one(store):
    sid = opened(store, annotated(), "test.pdb")
    store.apply_op(sid, "delete_chains", chains=["A"])
    store.apply_op(sid, "rename_chain", old_chain="H", new_chain="A")
    assert annotation_chains(store.export_bytes(sid, "pdb")[0].decode())["helix"] == {"L"}


def test_renamed_and_moved_residues_take_their_annotations_along(store):
    sid = opened(store, annotated(), "test.pdb")
    store.apply_op(sid, "rename_chain", old_chain="L", new_chain="Z")
    assert annotation_chains(store.export_bytes(sid, "pdb")[0].decode()) == {
        "helix": {"A", "Z"}, "link": {"A"}, "cispep": {"Z"}, "assembly": set("AHZG"), "seqres": set("AHZ")}
    store.apply_op(sid, "alter_chain", new_chain="Q", residues=pick("A", range(103, 115)))
    found = annotation_chains(store.export_bytes(sid, "pdb")[0].decode())
    assert (found["helix"], found["link"], found["assembly"]) == ({"Q", "Z"}, {"Q"}, set("AQHZG"))


def test_annotation_cut_by_an_edit_is_dropped(store):
    sid = opened(store, annotated(), "test.pdb")
    store.apply_op(sid, "delete_residues", residues=pick("A", [110]))
    found = annotation_chains(store.export_bytes(sid, "pdb")[0].decode())
    assert found["helix"] == {"L"} and found["link"] == {"A"}


def test_assembly_of_deleted_chains_leaves_no_empty_remark(store):
    own = annotated().replace("CHAINS: A, H, L, G", "CHAINS: A")
    sid = opened(store, own, "test.pdb")
    store.apply_op(sid, "delete_chains", chains=["A"])
    pdb = store.export_bytes(sid, "pdb")[0].decode()
    lists = [line.split("CHAINS:")[1].strip() for line in pdb.splitlines() if line.startswith("REMARK 350") and "CHAINS:" in line]
    assert lists == ["H, L, G"]
    assert pdb.count("REMARK 350 BIOMOLECULE:") == 1 and pdb.count("REMARK 350   BIOMT1") == 1
    assert [list(g.chains) for a in gemmi.read_pdb_string(pdb).assemblies for g in a.generators] == [["H", "L", "G"]]


def with_references() -> str:
    return official_cif() + (
        "loop_\n_struct_ref.id\n_struct_ref.entity_id\n_struct_ref.db_name\n_struct_ref.db_code\n_struct_ref.pdbx_db_accession\n"
        "1 1 UNP ONE_HUMAN P00001\n2 2 UNP TWO_HUMAN P00002\n"
        "loop_\n_struct_ref_seq.align_id\n_struct_ref_seq.ref_id\n_struct_ref_seq.pdbx_strand_id\n_struct_ref_seq.seq_align_beg\n"
        "_struct_ref_seq.seq_align_end\n_struct_ref_seq.db_align_beg\n_struct_ref_seq.db_align_end\n"
        "1 1 A 1 34 1 34\n2 1 H 1 34 1 34\n3 2 L 1 16 1 16\n")


def references(pdb: bytes | str) -> set[str]:
    return {line[12:42].strip() for line in (pdb.decode() if isinstance(pdb, bytes) else pdb).splitlines() if line.startswith("DBREF")}


def test_database_references_never_take_the_numbers_of_another_chain(store):
    """Chains A and H hold one protein with different author numbers."""
    pdb = store.export_bytes(opened(store, with_references()), "pdb")[0]
    assert len(references(pdb)) == 3
    sid = opened(store, pdb.decode(), "test.pdb")
    found = references(store.export_bytes(sid, "pdb")[0])
    assert found <= references(pdb) and any(line.startswith("L") for line in found)
    check_identities(cif(store, sid))


def test_workbench_history_keeps_database_references(store):
    sid = opened(store, with_references())
    before, shown = references(store.export_bytes(sid, "pdb")[0]), store.get_summary(sid)
    assert len(before) == 3
    store.apply_op(sid, "delete_chains", chains=["A"])
    store.sync_sessions([{k: shown[k] for k in ("session_id", "name", "data", "format", "source_path")} | {"editable": True}])
    assert references(store.export_bytes(sid, "pdb")[0]) == before
    assert identities(cif(store, sid)) == identities(official_cif())


# --- DSSP --------------------------------------------------------------------------------------------------------------

@needs_mkdssp
def test_session_matches_mkdssp_on_the_official_file(store, tmp_path):
    expected = official_dssp(official_cif(), tmp_path)
    assert len(expected) == 62 and "H" in expected.values()
    assert native(store, opened(store)) == expected


@needs_mkdssp
@pytest.mark.parametrize("name", EDITS)
def test_every_modelled_residue_is_assigned_after_an_edit(store, name, tmp_path):
    sid = opened(store)
    store.apply_op(sid, **EDITS[name][0])
    got = native(store, sid)
    st = store._sessions[sid].structure
    proteins = {(c.name, r.seqid.num, r.seqid.icode.strip()) for c in st[0] for r in c if r.name in THREE.values()}
    assert set(got) == proteins
    assert got == official_dssp(cif(store, sid), tmp_path)
    assert native(store, opened(store, cif(store, sid))) == got


@needs_mkdssp
def test_pdb_and_mmcif_of_one_structure_give_the_same_assignment(store):
    pdb = store.export_bytes(opened(store), "pdb")[0].decode()
    assert native(store, opened(store, pdb, "test.pdb")) == native(store, opened(store))


def test_residues_missing_from_the_result_are_reported(store, monkeypatch):
    sid = opened(store)
    st = store._sessions[sid].structure
    everything = {(c.name, r.seqid.num, r.seqid.icode.strip()): "H" for c in st[0] for r in c if r.name in THREE.values()}
    fake = dssp.DsspRuntime(dssp.Path("mkdssp-test-double"), None, (("partial", 1, 1),))
    monkeypatch.setattr(ss, "dssp_version", lambda _: dssp.DSSP_VERSION)
    short = dict(list(everything.items())[:-5])
    monkeypatch.setattr(ss, "run_dssp", lambda *_: short)
    result = ss.annotate_secondary_structure(st, fake)
    assert (result.method["name"], result.method["status"], result.method["version"]) == ("mkdssp", "partial", dssp.DSSP_VERSION)
    assert result.method["coverage"] == {"assigned": 57, "missing": 5, "incomplete_backbone": 0}
    assert "5" in result.method["reason"]
    assert result.assignments == short  # nothing is invented for the others
    ss._cache.clear()
    monkeypatch.setattr(ss, "run_dssp", lambda *_: everything)
    complete = ss.annotate_secondary_structure(st, fake).method
    assert complete["status"] == "assigned" and complete["coverage"]["missing"] == 0


def test_residue_without_a_complete_backbone_is_counted_but_not_an_error(store, monkeypatch):
    sid = opened(store)
    st = store._sessions[sid].structure
    st[0]["L"][4].remove_atom("O", "\0", gemmi.Element("O"))
    skipped = ("L", st[0]["L"][4].seqid.num, "")
    rest = {(c.name, r.seqid.num, r.seqid.icode.strip()): "C" for c in st[0] for r in c if r.name in THREE.values()}
    del rest[skipped]
    monkeypatch.setattr(ss, "dssp_version", lambda _: dssp.DSSP_VERSION)
    monkeypatch.setattr(ss, "run_dssp", lambda *_: rest)
    result = ss.annotate_secondary_structure(st, dssp.DsspRuntime(dssp.Path("mkdssp-test-double"), None, (("gap", 1, 1),)))
    assert result.method["status"] == "assigned"
    assert result.method["coverage"] == {"assigned": 61, "missing": 0, "incomplete_backbone": 1}
    assert skipped not in result.assignments


def test_missing_modified_residue_is_reported(monkeypatch, store):
    """Gemmi's table does not know every modified amino acid, such as D2T of 7K00."""
    sid = opened(store, official_cif().replace("TYR", "D2T"))
    st = store._sessions[sid].structure
    assert not gemmi.find_tabulated_residue("D2T").is_amino_acid()
    everything = {(c.name, r.seqid.num, r.seqid.icode.strip()): "H" for c in st[0] for r in c if r.entity_type == gemmi.EntityType.Polymer}
    modified = next(k for k in everything if k[0] == "A" and st[0]["A"][str(k[1])][0].name == "D2T")
    monkeypatch.setattr(ss, "dssp_version", lambda _: dssp.DSSP_VERSION)
    for number, (result, status) in enumerate((({k: v for k, v in everything.items() if k != modified}, "partial"), (everything, "assigned"))):
        monkeypatch.setattr(ss, "run_dssp", lambda *_, result=result: result)
        method = ss.annotate_secondary_structure(st, dssp.DsspRuntime(dssp.Path("mkdssp-test-double"), None, (("m", number, 1),))).method
        assert (method["status"], method["coverage"]["missing"]) == (status, int(status == "partial"))
