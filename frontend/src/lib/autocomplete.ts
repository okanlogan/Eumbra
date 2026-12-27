/**
 * Context-aware Tab autocomplete for Eumbra > Command Console.
 */
import { PYMOL_COLOR_GROUPS, getCustomColorNames } from "./pymolColors";

export const CONSOLE_COMMAND_NAMES: string[] = [
  "alias",
  "align",
  "alter",
  "angle",
  "as",
  "bfactor",
  "bg_color",
  "cbc",
  "center",
  "centerofmass",
  "clashes",
  "clear",
  "clip",
  "cls",
  "cnc",
  "color",
  "colour",
  "com",
  "contactmap",
  "count_atoms",
  "count_residues",
  "create",
  "delete",
  "dihedral",
  "disable",
  "dist",
  "distance",
  "docs",
  "enable",
  "eumbra",
  "extract",
  "fix_chains",
  "flick_spin",
  "fetch",
  "fit",
  "get_angle",
  "get_dihedral",
  "get_torsion",
  "get_view",
  "gpu",
  "hbonds",
  "help",
  "hide",
  "inertia",
  "label",
  "load",
  "load_session",
  "ls",
  "manual",
  "match_chains",
  "measure",
  "mol",
  "morph",
  "move",
  "movie",
  "opacity",
  "open_session",
  "orient",
  "per_chain_rms",
  "png",
  "preset",
  "profiles",
  "pwd",
  "pymol_run",
  "ramachandran",
  "redo",
  "reinitialize",
  "remap_chains",
  "remove",
  "reset",
  "rg",
  "rms",
  "rms_chains",
  "rms_cur",
  "rock",
  "roll",
  "run",
  "salt_bridges",
  "saltbridges",
  "save",
  "save_session",
  "scene",
  "select",
  "set_color",
  "set_view",
  "show",
  "source",
  "spin_inertia",
  "split_chains",
  "sysinfo",
  "torsion",
  "transparency",
  "turn",
  "undo",
  "unlabel",
  "util.cbc",
  "util.cnc",
  "view",
  "vmd_run",
  "zoom",
];

const ALL_PYMOL_COLOR_NAMES: string[] = PYMOL_COLOR_GROUPS.flatMap((g) =>
  g.colors.map((c) => c.name)
);

const SELECTION_KEYWORDS: string[] = [
  "all",
  "protein",
  "ligand",
  "ligands",
  "organic",
  "hetatm",
  "water",
  "solvent",
  "hydrogen",
  "backbone",
  "sidechain",
  "chain",
  "resi",
  "resn",
  "name",
  "elem",
  "byres",
  "within",
];

const REP_NAMES: string[] = [
  "cartoon",
  "sticks",
  "surface",
  "spheres",
  "lines",
  "ball_stick",
  "waters",
  "ligands",
];

export interface AutocompleteContext {
  objectNames: string[];
  selectionNames: string[];
  aliasNames?: string[];
}

export interface AutocompleteResult {
  nextInput: string;
  nextCursor: number;
  matches: string[];
  hintLine?: string;
}

function dedupPreserve(items: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const item of items) {
    if (!item || seen.has(item)) continue;
    seen.add(item);
    out.push(item);
  }
  return out;
}

function longestCommonPrefix(strings: string[]): string {
  if (strings.length === 0) return "";
  let prefixLen = strings[0].length;
  for (let i = 1; i < strings.length; i += 1) {
    const s = strings[i];
    let j = 0;
    const limit = Math.min(prefixLen, s.length);
    while (j < limit && strings[0][j].toLowerCase() === s[j].toLowerCase()) {
      j += 1;
    }
    prefixLen = j;
    if (prefixLen === 0) break;
  }
  return strings[0].slice(0, prefixLen);
}

function buildCandidates(cmdRaw: string, hasCommaBefore: boolean, ctx: AutocompleteContext): string[] {
  const cmd = cmdRaw.toLowerCase();
  const baseDynamic = [...ctx.objectNames, ...ctx.selectionNames];
  const customColors = getCustomColorNames();

  if (cmd === "color" || cmd === "colour") {
    if (!hasCommaBefore) {
      return dedupPreserve([
        "chain",
        "element",
        "ss",
        "ss_5state",
        "bfactor",
        "bfactor_thermal",
        "plddt",
        "coulomb",
        "rainbow",
        ...customColors,
        ...ALL_PYMOL_COLOR_NAMES,
        "black",
        ...baseDynamic,
      ]);
    }
    return dedupPreserve([...baseDynamic, ...SELECTION_KEYWORDS]);
  }

  if (cmd === "bg_color" || cmd === "bg") {
    return dedupPreserve(["black", "white", ...customColors, ...ALL_PYMOL_COLOR_NAMES]);
  }

  if (cmd === "show" || cmd === "hide" || cmd === "as" || cmd === "show_as") {
    if (!hasCommaBefore) {
      return dedupPreserve([...REP_NAMES, ...baseDynamic]);
    }
    return dedupPreserve([...baseDynamic, ...SELECTION_KEYWORDS]);
  }

  if (cmd === "remove") {
    return dedupPreserve(["solvent", "hydrogens", "hetatm", ...baseDynamic, ...SELECTION_KEYWORDS]);
  }

  if (cmd === "measure") {
    return dedupPreserve(["sasa", "rmsd", "dist", "angle", "dihedral", "torsion", "com", "rg", "inertia", ...baseDynamic]);
  }

  if (cmd === "com" || cmd === "centerofmass" || cmd === "rg" || cmd === "inertia") {
    return dedupPreserve(["include_solvent=", "include_hetero=", ...baseDynamic, ...SELECTION_KEYWORDS]);
  }

  if (cmd === "hbonds" || cmd === "clashes" || cmd === "saltbridges" || cmd === "salt_bridges") {
    const key = cmd === "salt_bridges" ? "saltbridges" : cmd;
    const options = {
      hbonds: ["cutoff=", "angle=", "h_distance=", "acceptor_angle=", "exclude_14=", "include_unverified="],
      clashes: ["method=", "overlap=", "exclude_14=", "hydrogens=", "flips=", "nuclear="],
      saltbridges: ["cutoff=", "include_his=", "include_unverified="],
    };
    return dedupPreserve(["clear", "inter_chain=", ...options[key], ...baseDynamic, ...SELECTION_KEYWORDS]);
  }

  if (cmd === "opacity" || cmd === "transparency") {
    return hasCommaBefore ? dedupPreserve([...REP_NAMES, ...baseDynamic]) : ["0.2", "0.5", "0.7", "1.0"];
  }

  if (cmd === "morph") {
    return dedupPreserve([...baseDynamic, "play", "pause", "stop", "seconds=", "loop="]);
  }

  if (cmd === "movie") return ["play", "stop", "seconds=", "loop="];
  if (cmd === "roll") return ["x", "y", "z", "stop"];

  if (cmd === "scene" || cmd === "view") {
    return ["save", "restore", "list", "delete", "clear"];
  }

  if (cmd === "preset") {
    return ["cartoon", "secstruct", "surface", "atoms", "sticks", "ligand", "publication"];
  }

  if (cmd === "save") {
    return hasCommaBefore ? dedupPreserve([...baseDynamic, ...SELECTION_KEYWORDS]) : [];
  }

  if (cmd === "mol") {
    return ["list"];
  }

  if (cmd === "turn" || cmd === "move") {
    return ["x", "y", "z"];
  }

  if (cmd === "clip") {
    return ["slab", "near", "far"];
  }

  if (cmd === "help" || cmd === "?") {
    return CONSOLE_COMMAND_NAMES;
  }

  if (
    cmd === "align" ||
    cmd === "fit" ||
    cmd === "rms" ||
    cmd === "rms_cur" ||
    cmd === "rms_chains" ||
    cmd === "per_chain_rms" ||
    cmd === "match_chains" ||
    cmd === "fix_chains" ||
    cmd === "remap_chains"
  ) {
    return dedupPreserve(ctx.objectNames);
  }

  if (cmd === "split_chains" || cmd === "splitchains") {
    return dedupPreserve(ctx.objectNames);
  }

  if (cmd === "delete" || cmd === "del") {
    return dedupPreserve(["all", ...baseDynamic]);
  }

  if (cmd === "label") {
    if (hasCommaBefore) {
      return ["resn", "resi", "chain", "name", "resn_resi"];
    }
    return dedupPreserve([...baseDynamic, ...SELECTION_KEYWORDS, "resn", "resi", "chain", "name"]);
  }

  if (
    cmd === "select" ||
    cmd === "sele" ||
    cmd === "extract" ||
    cmd === "create" ||
    cmd === "dist" ||
    cmd === "distance" ||
    cmd === "angle" ||
    cmd === "get_angle" ||
    cmd === "dihedral" ||
    cmd === "get_dihedral" ||
    cmd === "torsion" ||
    cmd === "get_torsion" ||
    cmd === "center" ||
    cmd === "orient" ||
    cmd === "zoom" ||
    cmd === "count_atoms" ||
    cmd === "count_residues" ||
    cmd === "unlabel"
  ) {
    return dedupPreserve([...baseDynamic, ...SELECTION_KEYWORDS]);
  }

  return dedupPreserve(baseDynamic);
}

export function completeConsoleInput(
  input: string,
  cursor: number,
  ctx: AutocompleteContext
): AutocompleteResult {
  const cur = Math.max(0, Math.min(cursor, input.length));

  let tokStart = cur;
  while (tokStart > 0 && !/[\s,]/.test(input[tokStart - 1])) {
    tokStart -= 1;
  }
  let tokEnd = cur;
  while (tokEnd < input.length && !/[\s,]/.test(input[tokEnd])) {
    tokEnd += 1;
  }

  const prefix = input.slice(tokStart, cur);
  const before = input.slice(0, tokStart).trim();

  const isFirstToken = before.length === 0;
  const firstCandidates = ctx.aliasNames
    ? dedupPreserve([...CONSOLE_COMMAND_NAMES, ...ctx.aliasNames])
    : CONSOLE_COMMAND_NAMES;
  const candidates = isFirstToken
    ? firstCandidates
    : buildCandidates(
        before.split(/[\s,]+/)[0],
        input.slice(0, tokStart).includes(","),
        ctx
      );

  const lowPrefix = prefix.toLowerCase();
  const matches = candidates.filter((c) => c.toLowerCase().startsWith(lowPrefix));

  if (matches.length === 0) {
    return { nextInput: input, nextCursor: cur, matches: [] };
  }

  if (matches.length === 1) {
    const completed = matches[0];
    const needsTrailingSpace = isFirstToken && !input.slice(tokEnd).startsWith(" ");
    const trailing = needsTrailingSpace ? " " : "";
    const nextInput = input.slice(0, tokStart) + completed + trailing + input.slice(tokEnd);
    const nextCursor = tokStart + completed.length + trailing.length;
    return { nextInput, nextCursor, matches };
  }

  const lcp = longestCommonPrefix(matches);
  let nextInput = input;
  let nextCursor = cur;
  if (lcp.length > prefix.length) {
    nextInput = input.slice(0, tokStart) + lcp + input.slice(tokEnd);
    nextCursor = tokStart + lcp.length;
  }

  const shown =
    matches.length > 24
      ? [...matches.slice(0, 24), `... (+${matches.length - 24} more)`]
      : matches;

  return {
    nextInput,
    nextCursor,
    matches,
    hintLine: `Tab matches: ${shown.join("   ")}`,
  };
}
