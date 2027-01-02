"""mmCIF entities, label numbers and header annotations that stay true to the atoms of a session.

A file says more than its atoms do: the full sequence of each polymer, also where residues are not modelled,
the label number of each residue in it, and which sugars form one glycan. Each residue carries its own share of this
(``entity_id``, ``subchain``, ``label_seq``, ``entity_type``), so it survives editing. After every change
``refresh_entities`` checks these records against the atoms, keeps what fits and replaces only what does not.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

import gemmi

POLYMER, NONPOLYMER = gemmi.EntityType.Polymer, gemmi.EntityType.NonPolymer
BRANCHED, WATER = gemmi.EntityType.Branched, gemmi.EntityType.Water
# REMARK records that list residues or chains one by one; REMARK 350 is updated instead
_RESIDUE_REMARKS = frozenset({"465", "470", "475", "480", "500", "525", "610", "615", "620", "630", "650", "700", "800"})
ResidueId = tuple[str, int, str]


@dataclass
class _Entity:
    name: str
    kind: gemmi.EntityType
    polymer_type: gemmi.PolymerType = gemmi.PolymerType.Unknown
    sequence: list[str] = field(default_factory=list)
    compound: str = ""
    subchains: dict[str, None] = field(default_factory=dict)
    joined: bool = False  # holds chains that had a record of their own


def _fits(residues: list[gemmi.Residue], sequence: list[str]) -> bool:
    """Every residue has a number, in rising order, at which the sequence names it."""
    last, site = 0, None
    for residue in residues:
        number = residue.label_seq
        if number is None or not last <= number <= len(sequence):
            return False
        here = (residue.seqid.num, residue.seqid.icode)
        if number == last and here != site:  # two residues may share a number only as variants of one position
            return False
        if number != last and here == site:
            return False
        if residue.name != sequence[number - 1] and residue.name not in sequence[number - 1].split(","):
            return False
        last, site = number, here
    return bool(residues)


def _align(chain: gemmi.Chain, entity: _Entity) -> list[int | None]:
    """Label numbers of the polymer of ``chain`` from an alignment that prefers gaps at chain breaks."""
    probe = gemmi.Structure()
    probe.add_model(gemmi.Model(1))
    copy = probe[0].add_chain(chain)
    for residue in copy:
        residue.subchain = "P" if residue.entity_type == POLYMER else "x"
        residue.label_seq = None
    record = gemmi.Entity("1")
    record.entity_type, record.polymer_type = POLYMER, entity.polymer_type
    record.full_sequence, record.subchains = entity.sequence, ["P"]
    probe.entities.append(record)
    probe.assign_label_seq_id(True)
    return [residue.label_seq for residue in copy if residue.entity_type == POLYMER]


class _Registry:
    """The entities of the file by name, and new ones for what they do not describe."""

    def __init__(self, st: gemmi.Structure):
        self.known = {
            e.name: _Entity(e.name, e.entity_type, e.polymer_type, list(e.full_sequence)) for e in st.entities
        }
        self.by_subchain = {sub: e.name for e in st.entities for sub in e.subchains}
        self.chain_records = st.input_format == gemmi.CoorFormat.Pdb  # SEQRES names its sequences by chain
        self._next = 1

    def of(self, residue: gemmi.Residue) -> _Entity | None:
        return self.known.get(residue.entity_id) or self.known.get(self.by_subchain.get(residue.subchain, ""))

    def _new(self, **details) -> _Entity:
        while str(self._next) in self.known:
            self._next += 1
        entity = _Entity(str(self._next), **details)
        self.known[entity.name] = entity
        return entity

    def polymer(self, sequence: list[str], polymer_type: gemmi.PolymerType, own: str = "") -> _Entity:
        for entity in self.known.values():
            if entity.kind == POLYMER and entity.sequence == sequence and entity.polymer_type == polymer_type:
                entity.joined |= self.chain_records and entity.name != own
                return entity
        return self._new(kind=POLYMER, polymer_type=polymer_type, sequence=sequence)

    def compound(self, residue: gemmi.Residue, kind: gemmi.EntityType) -> _Entity:
        """One entity per compound: an entity of the file belongs to the first compound found in it."""
        name = "" if kind == WATER else residue.name
        own = self.of(residue)
        if own is not None and own.kind == kind:
            own.compound = own.compound or name
            if own.compound == name:
                return own
        for entity in self.known.values():
            if entity.kind == kind and entity.subchains and entity.compound == name:
                return entity
        return self._new(kind=kind, compound=name)


class _Names:
    """Subchain names (label_asym_id) of one model; each belongs to one author chain."""

    def __init__(self, model: gemmi.Model):
        self.reserved = {residue.subchain for chain in model for residue in chain}
        self.used: set[str] = set()

    def take(self, wanted: str, fallback: Iterator[str]) -> str:
        if not wanted or wanted in self.used:
            wanted = next(name for name in fallback if name not in self.reserved and name not in self.used)
        self.used.add(wanted)
        return wanted


def _numbered(stem: str, first: str | None = None) -> Iterator[str]:
    if first:
        yield first
    number = 1
    while True:
        yield f"{stem}{number}"
        number += 1


def set_residues(chain: gemmi.Chain, residues: list[gemmi.Residue]) -> None:
    """Replace the residues of ``chain`` by these copies, the polymer first."""
    for index in range(len(chain) - 1, -1, -1):
        del chain[index]
    for residue in sorted(residues, key=lambda r: r.entity_type != POLYMER):
        chain.add_residue(residue)


def _gather_polymer(chain: gemmi.Chain) -> None:
    """Gemmi and mkdssp see only the first stretch of a polymer that is interrupted by other residues."""
    kinds = [residue.entity_type == POLYMER for residue in chain]
    if any(b and not a and any(kinds[:i]) for i, (a, b) in enumerate(zip(kinds, kinds[1:]), 1)):
        set_residues(chain, [residue.clone() for residue in chain])


def _label_polymer(chain: gemmi.Chain, registry: _Registry, names: _Names) -> None:
    residues = [residue for residue in chain if residue.entity_type == POLYMER]
    if not residues:
        return
    first = residues[0]
    entity = registry.of(first)
    if entity is None and registry.chain_records and not first.entity_id:
        entity = registry.known.get(chain.name)
    origin = (first.entity_id, "" if first.entity_id else first.subchain)
    if (
        entity is None or entity.kind != POLYMER or not entity.sequence
        or any((r.entity_id, "" if r.entity_id else r.subchain) != origin for r in residues)
    ):
        entity = None
    elif entity.polymer_type == gemmi.PolymerType.Unknown:  # SEQRES does not state it, and mkdssp needs it
        entity.polymer_type = chain.get_polymer().check_polymer_type()
    if entity is not None and not _fits(residues, entity.sequence):
        for residue, number in zip(residues, _align(chain, entity), strict=True):
            residue.label_seq = number
        if not _fits(residues, entity.sequence):
            entity = None
    if entity is None:
        # No usable record: the sequence is that of the modelled residues, numbered from 1
        sequence, last = [], None
        for residue in residues:
            here = (residue.seqid.num, residue.seqid.icode)
            if here == last:
                if residue.name not in sequence[-1].split(","):
                    sequence[-1] += f",{residue.name}"
            else:
                sequence.append(residue.name)
            residue.label_seq, last = len(sequence), here
        entity = registry.polymer(sequence, chain.get_polymer().check_polymer_type())
    elif entity.name != first.entity_id:
        entity = registry.polymer(entity.sequence, entity.polymer_type, own=entity.name)  # SEQRES has one record per chain
    subchain = names.take(first.subchain, _numbered(f"{chain.name}p", f"{chain.name}xp"))
    for residue in residues:
        residue.entity_id, residue.subchain = entity.name, subchain
    entity.subchains[subchain] = None


def _label_others(chain: gemmi.Chain, registry: _Registry, names: _Names) -> None:
    fallback = _numbered(f"{chain.name}x")
    glycan: tuple[str, str] | None = None  # (old name, new name) of the glycan that the last residue belongs to
    water = ""
    for residue in chain:
        kind = residue.entity_type
        if kind == POLYMER:
            glycan = None
            continue
        residue.label_seq = None
        old = residue.subchain
        if kind == BRANCHED:
            entity = registry.of(residue)
            if entity is not None and entity.kind == BRANCHED and old:
                if glycan is None or glycan[0] != old:
                    glycan = (old, names.take(old, fallback))
                residue.entity_id, residue.subchain = entity.name, glycan[1]
                entity.subchains[glycan[1]] = None
                continue
            kind = residue.entity_type = NONPOLYMER
        glycan = None
        entity = registry.compound(residue, kind)
        if kind == WATER:
            water = water or names.take(old, _numbered(f"{chain.name}w", f"{chain.name}xw"))
            residue.subchain = water
        else:
            residue.subchain = names.take(old, fallback)
        residue.entity_id = entity.name
        entity.subchains[residue.subchain] = None


def _update_assemblies(st: gemmi.Structure, kind: str, update: Callable[[list[str]], list[str]]) -> None:
    """Change the chain lists of the biological assemblies; an assembly without chains is removed."""
    for number in range(len(st.assemblies) - 1, -1, -1):
        generators = st.assemblies[number].generators
        for index in range(len(generators) - 1, -1, -1):
            names = list(getattr(generators[index], kind))
            if not names:
                continue
            setattr(generators[index], kind, update(names))
            if not getattr(generators[index], kind):
                del generators[index]
        if not len(generators):
            del st.assemblies[number]


def refresh_entities(st: gemmi.Structure, *, just_parsed: bool = False) -> None:
    """Make entities, subchains and label numbers agree with the atoms; keep the records of the file that fit."""
    st.remove_empty_chains()
    st.merge_chain_parts()
    # In a parsed PDB file only TER has decided the types so far; the residues tell more
    parsed_pdb = just_parsed and st.input_format == gemmi.CoorFormat.Pdb
    st.add_entity_types(parsed_pdb and not any(r.entity_id for model in st for chain in model for r in chain))
    registry = _Registry(st)
    renamed: dict[str, dict[str, None]] = {}
    for index, model in enumerate(st):
        for chain in model:
            _gather_polymer(chain)
        names = _Names(model)
        before = [residue.subchain for chain in model for residue in chain] if st.assemblies and index == 0 else []
        for chain in model:
            _label_polymer(chain, registry, names)
            _label_others(chain, registry, names)
        if before:
            for old, residue in zip(before, (r for chain in model for r in chain), strict=True):
                renamed.setdefault(old, {})[residue.subchain] = None

    kept = {name: entity for name, entity in registry.known.items() if entity.subchains}
    for index in range(len(st.entities) - 1, -1, -1):
        # DBREF of a PDB file gives the numbers of one chain: a joined entity would write them for the other chains
        if st.entities[index].name not in kept or kept[st.entities[index].name].joined:
            del st.entities[index]
    present = {e.name for e in st.entities}
    for name, entity in kept.items():
        if name not in present:
            st.entities.append(gemmi.Entity(name))
    for record in st.entities:  # records of the file are changed in place: they also hold database references
        entity = kept[record.name]
        record.entity_type, record.polymer_type = entity.kind, entity.polymer_type
        record.full_sequence, record.subchains = entity.sequence, list(entity.subchains)
    _update_assemblies(st, "subchains", lambda names: list({new: None for old in names for new in renamed.get(old, ())}))


# --- annotations -------------------------------------------------------------------------------------------------------

def residue_id(chain: str, seqid: gemmi.SeqId) -> ResidueId:
    return chain, seqid.num, seqid.icode.strip()


def _without_empty_assemblies(remarks: list[str]) -> list[str]:
    """Drop the operators of REMARK 350 that apply to no chain any more, and assemblies without operators."""
    def split(lines: list[str], mark: str) -> list[list[str]]:
        parts: list[list[str]] = [[]]
        for line in lines:
            if mark in line:
                parts.append([])
            parts[-1].append(line)
        return parts

    def named(lines: list[str]) -> bool:
        return any("CHAINS:" in line and line.split("CHAINS:", 1)[1].strip() for line in lines)

    places = [i for i, line in enumerate(remarks) if line.startswith("REMARK 350")]
    if not any("CHAINS:" in remarks[i] and not named([remarks[i]]) for i in places):
        return remarks
    intro, *assemblies = split([remarks[i] for i in places], "BIOMOLECULE:")
    kept = intro
    for assembly in assemblies:
        head, *operators = split(assembly, "APPLY THE FOLLOWING TO")
        operators = [lines for lines in operators if named(lines)]
        if operators:
            kept += head + [line for lines in operators for line in lines]
    return remarks[:places[0]] + kept + [line for line in remarks[places[0]:] if not line.startswith("REMARK 350")]


def update_annotations(
    st: gemmi.Structure,
    *,
    moved: dict[ResidueId, str] | None = None,
    renamed: dict[str, str] | None = None,
) -> None:
    """After an edit: helices, strands, bonds and assemblies follow their residues or go with them.

    ``moved`` maps residues to their new chain. ``renamed`` maps chains that gemmi's rename_chain has already renamed
    in the annotations of residues, but not in those of whole chains.
    """
    if len(st) == 0:
        return
    moved = moved or {}
    present: dict[ResidueId, set[str]] = {}
    for chain in st[0]:
        for residue in chain:
            present.setdefault(residue_id(chain.name, residue.seqid), set()).add(residue.name)

    def valid(address: gemmi.AtomAddress) -> bool:
        key = residue_id(address.chain_name, address.res_id.seqid)
        if key in moved:
            address.chain_name = moved[key]
            key = (moved[key], *key[1:])
        return address.res_id.name in present.get(key, ())

    def valid_modification(item) -> bool:
        key = residue_id(item.chain_name, item.res_id.seqid)
        if key in moved:
            item.chain_name = moved[key]
            key = (moved[key], *key[1:])
        return item.res_id.name in present.get(key, ())

    def same_chain(a: gemmi.AtomAddress, b: gemmi.AtomAddress) -> bool:
        both = [valid(a), valid(b)]  # both are updated
        return all(both) and a.chain_name == b.chain_name

    def keep(items, wanted: Callable) -> None:
        fits = [wanted(item) for item in items]
        end = len(fits)
        while end:  # whole runs at once: a large complex has thousands of bonds
            start = end - 1
            while start and fits[start - 1] == fits[end - 1]:
                start -= 1
            if not fits[start]:
                del items[start:end]
            end = start

    keep(st.helices, lambda h: same_chain(h.start, h.end))
    for sheet in st.sheets:
        keep(sheet.strands, lambda s: same_chain(s.start, s.end))
    keep(st.sheets, lambda s: len(s.strands) > 0)
    keep(st.connections, lambda c: all([valid(c.partner1), valid(c.partner2)]))
    keep(st.cispeps, lambda c: same_chain(c.partner_c, c.partner_n))
    keep(st.mod_residues, valid_modification)

    chains = {chain.name for chain in st[0]}
    targets: dict[str, dict[str, None]] = {}
    for (old, *_), new in moved.items():
        targets.setdefault(old, {old: None})[new] = None
    for old, new in (renamed or {}).items():
        targets[old] = {new: None}

    def chain_list(names: list[str]) -> list[str]:
        return list({new: None for old in names for new in targets.get(old, {old: None}) if new in chains})

    _update_assemblies(st, "chains", chain_list)
    remarks = []
    for line in st.raw_remarks:
        number = line[7:10].strip()
        if number == "350" and "CHAINS:" in line:
            head, names = line.split("CHAINS:", 1)
            line = f"{head}CHAINS: {', '.join(chain_list(names.replace(',', ' ').split()))}".rstrip()
        elif number in _RESIDUE_REMARKS:
            continue
        remarks.append(line)
    remarks = _without_empty_assemblies(remarks)
    if remarks != list(st.raw_remarks):
        st.raw_remarks = remarks


# --- history of the Workbench ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class EntityRecord:
    """What the PDB format cannot hold: entities, and the entity type, subchain and label number of each residue."""

    residues: tuple[tuple, ...]
    holder: gemmi.Structure  # without atoms; only Gemmi can copy the database references of an entity

    @classmethod
    def of(cls, st: gemmi.Structure) -> "EntityRecord":
        holder = gemmi.Structure()
        holder.entities = st.entities
        return cls(
            tuple(
                (c.name, r.seqid.num, r.seqid.icode, r.name, r.entity_type, r.entity_id, r.subchain, r.label_seq)
                for c in st[0] for r in c
            ),
            holder,
        )

    def restore(self, st: gemmi.Structure) -> bool:
        """Write the record onto a structure read from the text made of it; False if the residues differ."""
        residues = [(c.name, r) for c in st[0] for r in c]
        if [(c, r.seqid.num, r.seqid.icode, r.name) for c, r in residues] != [known[:4] for known in self.residues]:
            return False
        for (_, residue), known in zip(residues, self.residues):
            residue.entity_type, residue.entity_id, residue.subchain, residue.label_seq = known[4:]
        st.entities = self.holder.entities
        return True
