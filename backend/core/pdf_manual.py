"""Zero-dependency pure-Python PDF 1.4 generator for Eumbra_Command_Reference.pdf."""

from __future__ import annotations

import zlib
from pathlib import Path

PAGE_W = 595.28  # A4 width in pt
PAGE_H = 841.89  # A4 height in pt
MARGIN = 34.0
CONTENT_W = PAGE_W - 2 * MARGIN

PYMOL_PALETTE_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "reds",
        [
            ("red", "#ff0000"),
            ("tv_red", "#ff3333"),
            ("firebrick", "#b22222"),
            ("ruby", "#a61c50"),
            ("salmon", "#ff8888"),
            ("deepsalmon", "#ff6666"),
            ("warmpink", "#e63980"),
        ],
    ),
    (
        "greens",
        [
            ("green", "#00ff00"),
            ("tv_green", "#26e626"),
            ("forest", "#228b22"),
            ("lime", "#80ff00"),
            ("chartreuse", "#7fff00"),
            ("palegreen", "#98fb98"),
            ("teal", "#00bfa5"),
        ],
    ),
    (
        "blues",
        [
            ("blue", "#0044ff"),
            ("tv_blue", "#3366ff"),
            ("marine", "#0080cc"),
            ("slate", "#6680ff"),
            ("skyblue", "#3399ff"),
            ("deepblue", "#2940b3"),
        ],
    ),
    (
        "yellows",
        [
            ("yellow", "#ffee00"),
            ("tv_yellow", "#ffff33"),
            ("gold", "#ffcc00"),
            ("wheat", "#f5deb3"),
            ("paleyellow", "#ffff80"),
        ],
    ),
    (
        "magentas",
        [
            ("magenta", "#ff00ff"),
            ("lightmagenta", "#ff33cc"),
            ("purple", "#a600cc"),
            ("violet", "#b366ff"),
            ("hotpink", "#ff4da6"),
        ],
    ),
    (
        "cyans",
        [
            ("cyan", "#00e5ff"),
            ("aquamarine", "#66ffe0"),
            ("deepteal", "#009999"),
            ("greencyan", "#4dffb8"),
        ],
    ),
    (
        "oranges",
        [
            ("orange", "#ff8000"),
            ("tv_orange", "#ff8c1a"),
            ("brightorange", "#ffaa00"),
            ("sand", "#d4a359"),
        ],
    ),
    (
        "tints / grays",
        [
            ("white", "#ffffff"),
            ("gray90", "#e5e5e5"),
            ("gray70", "#b3b3b3"),
            ("gray50", "#808080"),
            ("gray30", "#4d4d4d"),
            ("carbon", "#333333"),
        ],
    ),
]


def _hex_rgb(hex_str: str) -> tuple[float, float, float]:
    h = hex_str.lstrip("#")
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def _pdf_escape(text: str) -> bytes:
    raw = text.encode("cp1252", errors="replace")
    out = bytearray()
    for b in raw:
        if b in (ord("\\"), ord("("), ord(")")):
            out.append(ord("\\"))
        out.append(b)
    return bytes(out)


def _wrap_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    words = text.split(" ")
    lines: list[str] = []
    cur = ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= max_chars:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [text]


class _PageCanvas:
    """Helper emitting PDF vector primitives in top-down Y coordinates."""

    def __init__(self) -> None:
        self._ops: list[str] = []

    def _y(self, top_y: float) -> float:
        return PAGE_H - top_y

    def rect(
        self,
        x: float,
        top_y: float,
        w: float,
        h: float,
        *,
        fill_hex: str | None = None,
        stroke_hex: str | None = None,
        line_w: float = 0.6,
    ) -> None:
        bottom_y = self._y(top_y + h)
        parts: list[str] = []
        if fill_hex:
            r, g, b = _hex_rgb(fill_hex)
            parts.append(f"{r:.3f} {g:.3f} {b:.3f} rg")
        if stroke_hex:
            r, g, b = _hex_rgb(stroke_hex)
            parts.append(f"{line_w:.2f} w {r:.3f} {g:.3f} {b:.3f} RG")
        parts.append(f"{x:.2f} {bottom_y:.2f} {w:.2f} {h:.2f} re")
        if fill_hex and stroke_hex:
            parts.append("B")
        elif fill_hex:
            parts.append("f")
        else:
            parts.append("S")
        self._ops.append(" ".join(parts))

    def line(self, x1: float, top_y1: float, x2: float, top_y2: float, stroke_hex: str, line_w: float = 0.6) -> None:
        r, g, b = _hex_rgb(stroke_hex)
        self._ops.append(
            f"{line_w:.2f} w {r:.3f} {g:.3f} {b:.3f} RG "
            f"{x1:.2f} {self._y(top_y1):.2f} m {x2:.2f} {self._y(top_y2):.2f} l S"
        )

    def text(
        self,
        x: float,
        top_y: float,
        value: str,
        *,
        font: str = "F1",
        size: float = 9.0,
        color_hex: str = "#111827",
    ) -> None:
        r, g, b = _hex_rgb(color_hex)
        esc = _pdf_escape(value).decode("latin1")
        baseline = self._y(top_y) - size * 0.82
        self._ops.append(
            f"BT /{font} {size:.2f} Tf {r:.3f} {g:.3f} {b:.3f} rg "
            f"{x:.2f} {baseline:.2f} Td ({esc}) Tj ET"
        )

    def draw_header_banner(self, title: str, subtitle: str, page_num: int, total_pages: int) -> float:
        self.rect(0, 0, PAGE_W, 56, fill_hex="#161210")
        self.rect(0, 56, PAGE_W, 3.0, fill_hex="#c68b59")
        self.text(MARGIN, 13, title, font="F2", size=14.0, color_hex="#f2eae4")
        self.text(MARGIN, 33, subtitle, font="F1", size=8.5, color_hex="#b0a195")
        self.text(
            PAGE_W - MARGIN - 48,
            16,
            f"Page {page_num} / {total_pages}",
            font="F4",
            size=8.0,
            color_hex="#d9a06c",
        )
        return 72.0

    def draw_footer(self, page_num: int, total_pages: int) -> None:
        self.line(MARGIN, PAGE_H - 28, PAGE_W - MARGIN, PAGE_H - 28, "#d6cbc2", 0.5)
        self.text(
            MARGIN,
            PAGE_H - 23,
            "Eumbra - Fovea 3D & Structural Bioinformatics Suite | Console & Selection Quick Reference",
            font="F1",
            size=7.5,
            color_hex="#6b5b50",
        )
        self.text(
            PAGE_W - MARGIN - 36,
            PAGE_H - 23,
            f"{page_num} / {total_pages}",
            font="F3",
            size=7.5,
            color_hex="#6b5b50",
        )

    def draw_section_title(self, y: float, label: str) -> float:
        self.rect(MARGIN, y, 4.0, 15.0, fill_hex="#c68b59")
        self.rect(MARGIN + 4.0, y, CONTENT_W - 4.0, 15.0, fill_hex="#201a16")
        self.text(MARGIN + 10.0, y + 3.0, label, font="F2", size=9.0, color_hex="#f2eae4")
        return y + 18.0

    def draw_table(
        self,
        y: float,
        headers: tuple[str, str, str],
        rows: list[tuple[str, str, str]],
        col_widths: tuple[float, float, float] = (176.0, 213.0, 138.28),
    ) -> float:
        w1, w2, w3 = col_widths
        x1 = MARGIN
        x2 = x1 + w1
        x3 = x2 + w2

        # Header row
        self.rect(x1, y, CONTENT_W, 14.0, fill_hex="#ede6e1", stroke_hex="#d6cbc2", line_w=0.5)
        self.text(x1 + 5, y + 3.0, headers[0], font="F2", size=7.8, color_hex="#161210")
        self.text(x2 + 5, y + 3.0, headers[1], font="F2", size=7.8, color_hex="#161210")
        self.text(x3 + 5, y + 3.0, headers[2], font="F2", size=7.8, color_hex="#161210")
        cur_y = y + 14.0

        for idx, (c1, c2, c3) in enumerate(rows):
            l1 = _wrap_text(c1, max(12, int((w1 - 10) / 4.35)))
            l2 = _wrap_text(c2, max(14, int((w2 - 10) / 4.15)))
            l3 = _wrap_text(c3, max(12, int((w3 - 10) / 4.15)))
            n_lines = max(len(l1), len(l2), len(l3))
            row_h = max(12.2, 4.2 + n_lines * 8.4)
            bg = "#ffffff" if idx % 2 == 0 else "#faf7f5"
            self.rect(x1, cur_y, CONTENT_W, row_h, fill_hex=bg, stroke_hex="#e5ddd6", line_w=0.4)
            self.line(x2, cur_y, x2, cur_y + row_h, "#e5ddd6", 0.4)
            self.line(x3, cur_y, x3, cur_y + row_h, "#e5ddd6", 0.4)

            for li, ln in enumerate(l1):
                self.text(x1 + 5, cur_y + 2.4 + li * 8.4, ln, font="F4", size=7.1, color_hex="#7c471e")
            for li, ln in enumerate(l2):
                self.text(x2 + 5, cur_y + 2.4 + li * 8.4, ln, font="F1", size=7.4, color_hex="#201a16")
            for li, ln in enumerate(l3):
                self.text(x3 + 5, cur_y + 2.4 + li * 8.4, ln, font="F3", size=7.0, color_hex="#2b5b84")

            cur_y += row_h
        return cur_y + 5.0

    def to_stream_bytes(self) -> bytes:
        return "\n".join(self._ops).encode("latin1")


def _build_pdf_bytes(pages: list[_PageCanvas]) -> bytes:
    """Assemble a valid %PDF-1.4 binary document with zlib-compressed page streams."""
    # Object numbering:
    # 1: Catalog, 2: Pages
    # 3..6: Fonts F1..F4
    # For each page i: (7 + 2*i) Page, (8 + 2*i) Contents
    objects: dict[int, bytes] = {}
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"

    font_defs = [
        (3, b"/Helvetica"),
        (4, b"/Helvetica-Bold"),
        (5, b"/Courier"),
        (6, b"/Courier-Bold"),
    ]
    for obj_id, basefont in font_defs:
        objects[obj_id] = (
            b"<< /Type /Font /Subtype /Type1 /BaseFont "
            + basefont
            + b" /Encoding /WinAnsiEncoding >>"
        )

    page_refs: list[bytes] = []
    font_dict = b"<< /F1 3 0 R /F2 4 0 R /F3 5 0 R /F4 6 0 R >>"
    for idx, canvas in enumerate(pages):
        page_id = 7 + 2 * idx
        stream_id = page_id + 1
        page_refs.append(f"{page_id} 0 R".encode("ascii"))
        raw_stream = canvas.to_stream_bytes()
        comp = zlib.compress(raw_stream, level=6)
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W:.2f} {PAGE_H:.2f}] "
            f"/Resources << /Font "
        ).encode("ascii") + font_dict + f" >> /Contents {stream_id} 0 R >>".encode("ascii")
        objects[stream_id] = (
            f"<< /Length {len(comp)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + comp
            + b"\nendstream"
        )

    kids = b" ".join(page_refs)
    objects[2] = (
        f"<< /Type /Pages /Kids [ ".encode("ascii")
        + kids
        + f" ] /Count {len(pages)} >>".encode("ascii")
    )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    max_id = max(objects.keys())
    offsets: dict[int, int] = {0: 0}
    for obj_id in range(1, max_id + 1):
        offsets[obj_id] = len(out)
        out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        out.extend(objects[obj_id])
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {max_id + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, max_id + 1):
        out.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))

    out.extend(
        (
            f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def generate_command_reference_pdf(output_path: Path) -> Path:
    """Generate the 3-page Eumbra_Command_Reference.pdf cheat sheet."""
    total_pages = 3
    p1 = _PageCanvas()
    y = p1.draw_header_banner(
        "Eumbra Command Reference",
        "Fovea 3D Console Commands, Selection Expressions, Tab Autocomplete & Color Palette",
        1,
        total_pages,
    )

    y = p1.draw_section_title(y, "1. Loading, Saving, Object Management & Scripts")
    y = p1.draw_table(
        y,
        ("Command Syntax", "Description", "Example"),
        [
            ("load <path>", "Open local structure file (.pdb, .cif, .gz, .sdf, ...)", "load C:/data/4L0P.pdb"),
            ("fetch <id>", "Download PDB/mmCIF from RCSB PDB or AlphaFold DB", "fetch 2I0F | fetch P04637"),
            ("save [path]", "Save active object (.pdb / .cif) or open Save As dialog", "save C:/out/clean.cif"),
            ("save_session | load_session", "Save or restore full .eumbra session (objects, styles, camera)", "save_session work.eumbra"),
            ("create / extract <n>, <s>", "create copies; ONLY extract removes atoms from the source", "extract ligA, 2I0F and chain A"),
            ("split_chains [obj]", "Split all chains into separate <obj>_chain_<X> objects", "split_chains 2I0F"),
            ("alter <sel>, chain='X'", "Rename a chain / move residues to chain X (undoable)", "alter chain B, chain='Bnew'"),
            ("match_chains [mob, tgt]", "Relabel chain IDs to the optimal mapping (swaps atomic)", "match_chains model, native"),
            ("select [name,] <sel>", "Store selection into named selection (default: sele)", "select iface, byres chain A within 4.5 of chain B"),
            ("enable / disable <tgt>", "Show or hide a loaded object, 'all', or selection", "disable fold_2i0f_af_model_0"),
            ("delete <obj | sel | all>", "Close an object, delete selection, or clear scene", "delete all"),
            ("reinitialize", "Clear all objects, reset camera/background & console log", "reinitialize"),
            ("ls  |  mol list", "List all loaded objects with chain, residue & atom counts", "ls"),
            ("@<pml> | run <pml|py>", "Execute .pml macro or Python script (EUMBRA_ACTIVE_PATH)", "@setup.pml | run analyze.py"),
            ("source | vmd_run <tcl>", "Run external VMD TCL script (vmd -dispdev text)", "source analysis.tcl"),
            ("pymol_run <script>", "Pass .pml/.py script to configured external PyMOL", "pymol_run render.pml"),
            ("alias <k>, <cmd> | help [c]", "Define console shortcut or print topic help", "alias cbc, util.cbc | help clip"),
            ("png [file] | docs", "Save 3D viewport PNG or this Command Reference PDF", "png view.png | docs"),
        ],
    )

    y = p1.draw_section_title(y, "2. Camera, Clipping, Views & Visual Presets")
    y = p1.draw_table(
        y,
        ("Command Syntax", "Description", "Example"),
        [
            ("orient / zoom [sel]", "PCA principal-axis align (orient) or box-fit zoom with SLERP tween", "orient 2I0F | zoom chain A"),
            ("center [sel] | reset", "Smoothly center pivot (preserving angle) or reset canonical view", "center | reset"),
            ("turn / move <x|y|z>, <val>", "Rotate camera (deg) or translate view (units)", "turn y, 45 | move x, 10"),
            ("rock", "Toggle gentle continuous scene oscillation on/off", "rock"),
            ("clip <slab|near|far>, <v>", "Adjust near/far clipping planes or slab width", "clip slab, 40 | clip near, -10"),
            ("get_view | set_view <j>", "Print or restore exact 8/10-element camera view", "get_view"),
            ("preset <name>", "Apply cartoon, secstruct, surface, atoms, sticks, publication", "preset secstruct"),
            ("bg_color <color>", "Set 3D canvas background (black, white, or #hex)", "bg_color white"),
        ],
    )

    y = p1.draw_section_title(y, "3. Representations, Coloring & Labels")
    y = p1.draw_table(
        y,
        ("Command Syntax", "Description", "Example"),
        [
            ("show / hide / as <rep>", "Add, hide, or replace rep (cartoon, sticks, surface, spheres, lines)", "as cartoon | show sticks, hetatm"),
            ("color <c>, [obj] chain X", "Chain color -> copy <obj>_chain_X; parent keeps all atoms", "colour green, 5FJV chain A | 5FJV/A"),
            ("set_color <name>, [r,g,b]", "Register runtime RGB color (0-1 or 0-255) for 'color'", "set_color bronze, [0.78,0.55,0.35]"),
            ("util.cbc | util.cnc", "Color polymer chains vibrantly / atoms by element", "util.cbc 2I0F | util.cnc"),
            ("label <sel>[, <prop>]", "Add 3D labels (resn, resi, chain, name, resn_resi) / unlabel", "label sele, resn | unlabel"),
        ],
    )
    assert y < PAGE_H - 32, f"Page 1 overflowed: y={y}"
    p1.draw_footer(1, total_pages)

    # Page 2
    p2 = _PageCanvas()
    y = p2.draw_header_banner(
        "Eumbra Command Reference",
        "Structure Editing, Alignment, Fovea Plots & Selection Expressions",
        2,
        total_pages,
    )

    y = p2.draw_section_title(y, "4. Non-Destructive Structure Editing & History")
    y = p2.draw_table(
        y,
        ("Command Syntax", "Description", "Example"),
        [
            ("remove solvent / hydrogens", "Delete crystal waters or hydrogens with Undo support", "remove solvent"),
            ("remove hetatm", "Remove non-polymer ligands while preserving MSE & waters", "remove hetatm"),
            ("remove <sel>", "Delete residues matching selection expression", "remove chain B"),
            ("undo  |  redo", "Step backward/forward through up to 50 unified workbench states", "undo"),
        ],
    )

    y = p2.draw_section_title(y, "5. Alignment, Fitting, Quantitative Metrics & Fovea Plots")
    y = p2.draw_table(
        y,
        ("Command Syntax", "Description", "Example"),
        [
            ("align / fit <mob>, <tgt>", "BLOSUM62 + float64 Kabsch CA superposition (auto if 2 objs)", "align model, native | fit m, n"),
            ("rms <o1[/c]>, <o2[/c]> | rms_cur", "Aligned or current CA RMSD (whole object or chain-scoped)", "rms model/A, native/A | rms m, n"),
            ("rms_chains [mob, tgt[, obj]]", "Matched per-chain Full & Pruned CA RMSD + Mean + Complex", "rms_chains model, native | per_chain_rms"),
            ("measure sasa / rmsd", "Compute Complex/per-chain/interface SASA or aligned CA RMSD", "measure sasa | measure rmsd m n"),
            ("dist [name,] <s1>, <s2>", "Draw dashed A distance between selections (or click mode)", "dist d1, chain A and resi 10, chain B and resi 5"),
            ("angle / get_angle a, b, c", "Bond angle in degrees at b. Each selection must match one atom.", "angle a, b, c"),
            ("dihedral / get_dihedral a, b, c, d", "Signed torsion about b-c. Select four atoms in order.", "dihedral a, b, c, d"),
            ("hbonds [s1[, s2]]", "Hydrogen bonds (D-A 3.5 A, H-A 2.5 A, 120 deg). Calculated H is marked.", "hbonds protein, ligand cutoff=3.5"),
            ("clashes [s1[, s2]]", "VdW overlaps from 0.4 A. method=all_atom: MolProbity Clashscore.", "clashes overlap=0.4 | clashes method=all_atom"),
            ("roll [x|y|z] [deg/s]", "Rotate the view continuously. roll stop ends it.", "roll y 30"),
            ("movie [scene1, scene2...]", "Fly the camera through saved scenes", "movie a, b seconds=3 loop=on"),
            ("morph <obj1>, <obj2>", "Morph between two aligned conformations", "morph open, closed loop=on"),
            ("saltbridges [s1[, s2]]", "Oppositely charged groups with N-O within 4 A. HIS is optional.", "saltbridges chain A, chain B"),
            ("count_atoms / count_residues", "Print exact atom or residue counts for scene/object/sel", "count_atoms 2I0F | count_residues"),
            ("ramachandran", "Open interactive Ramachandran (phi/psi) plot & outlier sync", "ramachandran"),
            ("contactmap [cutoff]", "Open interactive CA/CB distance matrix & contact map", "contactmap 8.0"),
            ("profiles | bfactor", "Open per-residue B-factor/pLDDT, SASA/RSA & 5-state SS plot", "profiles"),
            ("clear  |  cls  |  help [cmd]", "Clear console log output or show command help", "clear | help align"),
        ],
    )

    y = p2.draw_section_title(y, "6. Structural Selection Expression Syntax")
    y = p2.draw_table(
        y,
        ("Selection Term", "Meaning", "Example"),
        [
            ("all  |  *", "All atoms in the target structure", "show lines, all"),
            ("protein  |  polymer", "Polymer residues (excludes non-polymer HETATM & water)", "as cartoon, protein"),
            ("hetatm  |  ligands", "Ligands / non-polymer HETATM excluding waters and MSE", "show sticks, hetatm"),
            ("water  |  solvent", "Water molecules (HOH, WAT, DOD)", "hide water"),
            ("backbone  |  sidechain", "Protein N, CA, C, O backbone vs. sidechain atoms", "show lines, sidechain"),
            ("chain <ID[,ID2]>", "Specific chain(s) by chain ID", "select chAB, chain A+B"),
            ("resi / resid <range>", "Residue sequence number, list, or range", "select pocket, resi 10-50"),
            ("resn <name[,name2]>", "Residue 3-letter code(s)", "show spheres, resn ATP"),
            ("name / elem <tok>", "Atom name (CA, N, OG) or chemical element (N, O, S, ZN)", "select ca, name CA"),
            ("within <d> of <sel>", "Atoms within <d> Angstroms of another selection", "select env, byres hetatm within 4.5 of chain A"),
            ("byres <sel>", "Expand any atom match to complete residues", "select ifc, byres chain A within 4.5 of chain B"),
            ("and / or / not / (...)", "Boolean logic & object prefixes ('<obj> and <sel>', '<obj>/<ch>')", "color gold, 2I0F and chain A | 2I0F/A"),
        ],
    )
    assert y < PAGE_H - 32, f"Page 2 overflowed: y={y}"
    p2.draw_footer(2, total_pages)

    # Page 3
    p3 = _PageCanvas()
    y = p3.draw_header_banner(
        "Eumbra Command Reference",
        "Autocomplete, Shortcuts, Interaction Analysis, CA-lDDT, Corrected Export & Color Dictionary",
        3,
        total_pages,
    )

    y = p3.draw_section_title(y, "7. Console Tab Autocomplete & Fovea 3D Shortcuts")
    y = p3.draw_table(
        y,
        ("Shortcut / Key", "Context", "Behavior"),
        [
            ("Tab", "Console first token", "Completes command names (align, as, color, count_atoms, util.cbc, ...)"),
            ("Tab (1 match)", "Console argument", "Completes unique object name, selection, palette color, or keyword"),
            ("Tab (2+ matches)", "Console argument", "Expands Longest Common Prefix (LCP) and prints matching candidates"),
            ("ArrowUp/Down  |  Multi-Paste", "Console input", "History (50 cmds); multi-line & ';' paste runs sequentially (# ignored)"),
            ("Ctrl+O / Ctrl+S / Shift+S", "Fovea 3D", "Open Structure / Save Session (.eumbra) / Save Session As"),
            ("Ctrl+Z  /  Ctrl+Y", "Fovea 3D", "Unified Undo / Redo (Ctrl+Shift+Z also redoes; 50 steps)"),
            ("Delete  /  Esc", "Fovea 3D", "Delete residues in (sele) / Clear (sele) & pending measurement"),
            ("Right-Click (3D View)", "Fovea 3D", "Quick menu: Orient (Visible), Zoom (Visible), Reset View, Bg, PNG"),
            ("Drag / Shift / Ctrl", "SEQ Sequence Strip", "Click/drag range, Shift+click range, Ctrl+click toggle residues"),
        ],
        col_widths=(135.0, 115.0, 277.28),
    )

    y = p3.draw_section_title(y, "8. Interaction Analysis, MolProbity Clashscore, CA-lDDT & Corrected Export")
    y = p3.draw_table(
        y,
        ("Command / Option", "Meaning", "Example"),
        [
            ("hbonds [options]", "explicit H: in the file. calculated H: placed from heavy atoms. candidate: possible, not confirmed, no angle.", "hbonds chain A angle=130 h_distance=2.4"),
            ("  include_unverified=on", "Also list residues with unknown chemistry. By default only their number is reported.", "hbonds protein, ligand include_unverified=on"),
            ("saltbridges include_his=on", "Each pair of charged groups once. Centroids within 4 A too: salt bridge, else N-O bridge. Adds HIS of unknown protonation.", "saltbridges chain A, chain B include_his=on"),
            ("clashes method=heavy", "Default: heavy atoms only, no Clashscore. Overlap = sum of VdW radii - distance.", "clashes chain A, chain B overlap=0.6"),
            ("clashes method=all_atom", "Reduce adds H, Probe finds clashes (Tool Manager). Clashscore: clashes from 0.4 A per 1000 non-water atoms, whole structure.", "clashes method=all_atom"),
            ("  hydrogens= nuclear= flips=", "Neutron data: keep the H/D of the file, nuclear radii. flips=on lets Reduce flip Asn/Gln/His.", "clashes method=all_atom hydrogens=keep nuclear=on"),
            ("CA-lDDT (Batch, CA Dev)", "Share of native CA distances below 15 A kept within 0.5/1/2/4 A. Parts missing in the model lower it. Not pLDDT.", "Batch: lDDT coverage, CA-lDDT CSV | Fovea: CA Dev > Show CA-lDDT"),
            ("match_chains [m, t[, rmsd|tm]]", "Renames chain IDs only, by the RMSD map (default) or TM map. The maps can differ, also in symmetric assemblies.", "match_chains model, native, tm"),
            ("*_corrected.pdb / .cif", "Chain IDs renamed, no subunit moved or swapped: a quaternary mismatch is not repaired, Complex TM stays the same.", "Notes in file: REMARK 999 EUMBRA (PDB), _eumbra_correction (CIF)"),
        ],
        col_widths=(144.0, 251.0, 132.28),
    )

    y = p3.draw_section_title(y, "9. Categorized Standard Color Palette Quick Reference (47 Named Colors + black)")
    y += 4.0

    gap = 10.0
    col_w = (CONTENT_W - 2 * gap) / 3.0
    columns = [[PYMOL_PALETTE_GROUPS[i] for i in picks] for picks in ((0, 1), (2, 3, 5), (4, 6, 7))]  # balanced heights
    col_y = [y, y, y]

    for col, grp_name, items in [(c, *group) for c, groups in enumerate(columns) for group in groups]:
        gx = MARGIN + col * (col_w + gap)
        gy = col_y[col]
        box_h = 16.0 + len(items) * 12.5 + 4.0
        p3.rect(gx, gy, col_w, box_h, fill_hex="#faf7f5", stroke_hex="#d6cbc2", line_w=0.6)
        p3.rect(gx, gy, col_w, 15.0, fill_hex="#201a16", stroke_hex="#201a16", line_w=0.4)
        p3.text(gx + 8.0, gy + 3.0, grp_name.upper(), font="F2", size=8.0, color_hex="#f2eae4")

        row_y = gy + 18.0
        for cname, chex in items:
            # Color swatch with dark outline so light tints stay crisp
            p3.rect(gx + 8.0, row_y + 1.5, 14.0, 9.5, fill_hex=chex, stroke_hex="#4a3b31", line_w=0.5)
            p3.text(gx + 28.0, row_y + 2.0, cname, font="F4", size=8.0, color_hex="#161210")
            p3.text(gx + col_w - 52.0, row_y + 2.0, chex, font="F3", size=7.8, color_hex="#5c4d42")
            row_y += 12.5

        col_y[col] = gy + box_h + 7.0

    assert max(col_y) - 7.0 < PAGE_H - 32, f"Page 3 overflowed: y={max(col_y) - 7.0}"
    p3.draw_footer(3, total_pages)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(_build_pdf_bytes([p1, p2, p3]))
    return output_path


if __name__ == "__main__":
    dest = Path(__file__).resolve().parent.parent.parent / "docs" / "Eumbra_Command_Reference.pdf"
    generate_command_reference_pdf(dest)
    print(f"Generated {dest} ({dest.stat().st_size} bytes)")
