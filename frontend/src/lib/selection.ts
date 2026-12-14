/**
 * PyMOL + VMD selection expression translator into 3Dmol.js AtomSelectionSpec.
 */
import type { NamedSelection, ResidueKey } from "../types/api";

export class SelectionParseError extends Error {}

export interface SelectionContext {
  namedSelections: Record<string, NamedSelection>;
}

const KEYWORDS = new Set([
  "and",
  "or",
  "not",
  "byres",
  "within",
  "of",
  "chain",
  "resi",
  "resid",
  "resn",
  "name",
  "elem",
  "all",
  "protein",
  "polymer",
  "water",
  "waters",
  "solvent",
  "hetatm",
  "organic",
  "ligand",
  "ligands",
  "hydrogen",
  "hydrogens",
  "h.",
  "backbone",
  "bb",
  "sidechain",
  "sc",
  "to",
]);

function tokenize(expr: string): string[] {
  const tokens: string[] = [];
  let i = 0;
  while (i < expr.length) {
    const ch = expr[i];
    if (/\s/.test(ch)) {
      i += 1;
      continue;
    }
    if (ch === "(" || ch === ")") {
      tokens.push(ch);
      i += 1;
      continue;
    }
    let j = i;
    while (j < expr.length && !/[\s()]/.test(expr[j])) {
      j += 1;
    }
    tokens.push(expr.slice(i, j));
    i = j;
  }
  return tokens;
}

export function residuesToSpec(residues: ResidueKey[]): Record<string, any> {
  if (!residues || residues.length === 0) {
    return { resi: [-999999] };
  }
  const byChain = new Map<string, number[]>();
  for (const r of residues) {
    const arr = byChain.get(r.chain) || [];
    arr.push(r.seq);
    byChain.set(r.chain, arr);
  }
  const parts = Array.from(byChain.entries()).map(([chain, seqs]) => ({
    chain,
    resi: Array.from(new Set(seqs)),
  }));
  return parts.length === 1 ? parts[0] : { or: parts };
}

function expandResiSpec(rawTokens: string[]): number[] {
  const joined = rawTokens.join(" ");
  const normalized = joined.replace(/\s+to\s+/gi, "-").replace(/[+,]/g, " ");
  const nums: number[] = [];
  for (const part of normalized.split(/\s+/).filter(Boolean)) {
    const mRange = /^(-?\d+)-(-?\d+)$/.exec(part);
    if (mRange) {
      const start = Number(mRange[1]);
      const end = Number(mRange[2]);
      const lo = Math.min(start, end);
      const hi = Math.max(start, end);
      if (hi - lo > 10000) {
        throw new SelectionParseError(`Residue range too large: ${part}`);
      }
      for (let k = lo; k <= hi; k += 1) {
        nums.push(k);
      }
    } else if (/^-?\d+$/.test(part)) {
      nums.push(Number(part));
    } else {
      throw new SelectionParseError(`Invalid residue number token: '${part}'`);
    }
  }
  if (nums.length === 0) {
    throw new SelectionParseError("Empty residue selection");
  }
  return nums;
}

function splitListArg(raw: string): string[] {
  return raw
    .split(/[+,]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function parseSelectionExpr(
  expr: string,
  ctx: SelectionContext = { namedSelections: {} }
): Record<string, any> {
  const trimmed = expr.trim();
  if (!trimmed || trimmed === "*" || trimmed.toLowerCase() === "all") {
    return {};
  }

  const tokens = tokenize(trimmed);
  let pos = 0;

  const peek = () => tokens[pos];
  const consume = () => tokens[pos++];

  const parseOr = (): Record<string, any> => {
    const parts: Record<string, any>[] = [parseAnd()];
    while (peek()?.toLowerCase() === "or") {
      consume();
      parts.push(parseAnd());
    }
    return parts.length === 1 ? parts[0] : { or: parts };
  };

  const parseAnd = (): Record<string, any> => {
    const parts: Record<string, any>[] = [parseWithin()];
    while (peek()?.toLowerCase() === "and") {
      consume();
      parts.push(parseWithin());
    }
    return parts.length === 1 ? parts[0] : { and: parts };
  };

  const parseWithin = (): Record<string, any> => {
    // Support prefix: within 4.5 of <expr>
    if (peek()?.toLowerCase() === "within") {
      consume();
      const distTok = consume();
      const dist = Number(distTok);
      if (!Number.isFinite(dist) || dist <= 0) {
        throw new SelectionParseError(`Invalid distance after 'within': '${distTok ?? ""}'`);
      }
      if (peek()?.toLowerCase() !== "of") {
        throw new SelectionParseError("Expected 'of' after 'within <distance>'");
      }
      consume();
      const target = parseWithin();
      return { within: { distance: dist, sel: target } };
    }

    const left = parseUnary();
    if (peek()?.toLowerCase() === "within") {
      consume();
      const distTok = consume();
      const dist = Number(distTok);
      if (!Number.isFinite(dist) || dist <= 0) {
        throw new SelectionParseError(`Invalid distance after 'within': '${distTok ?? ""}'`);
      }
      if (peek()?.toLowerCase() !== "of") {
        throw new SelectionParseError("Expected 'of' after 'within <distance>'");
      }
      consume();
      const right = parseWithin();
      return { ...left, within: { distance: dist, sel: right } };
    }
    return left;
  };

  const parseUnary = (): Record<string, any> => {
    const tok = peek();
    if (!tok) {
      throw new SelectionParseError("Unexpected end of selection expression");
    }
    const low = tok.toLowerCase();
    if (low === "not" || tok === "!") {
      consume();
      return { not: parseUnary() };
    }
    if (low === "byres") {
      consume();
      const inner = parseUnary();
      return { ...inner, byres: true };
    }
    return parsePrimary();
  };

  const readArgTokensUntilStop = (allowTo = false): string[] => {
    const collected: string[] = [];
    while (pos < tokens.length) {
      const next = tokens[pos];
      const nextLow = next.toLowerCase();
      if (next === ")" || next === "(") break;
      if (nextLow === "and" || nextLow === "or" || nextLow === "within" || nextLow === "of") {
        break;
      }
      if (collected.length > 0 && KEYWORDS.has(nextLow) && !(allowTo && nextLow === "to")) {
        break;
      }
      collected.push(consume());
    }
    return collected;
  };

  const parsePrimary = (): Record<string, any> => {
    const tok = consume();
    if (!tok) {
      throw new SelectionParseError("Unexpected end of selection");
    }
    if (tok === "(") {
      const inner = parseOr();
      if (consume() !== ")") {
        throw new SelectionParseError("Unclosed '(' in selection expression");
      }
      return inner;
    }

    const low = tok.toLowerCase();

const WATER_RESNS = ["HOH", "WAT", "DOD", "H2O", "SOL", "TIP", "TIP3", "SPC"];

    if (low === "all" || tok === "*") return {};
    if (low === "protein" || low === "polymer") {
      return { hetflag: false };
    }
    if (low === "water" || low === "waters" || low === "solvent") {
      return { resn: WATER_RESNS };
    }
    if (low === "hetatm" || low === "organic" || low === "ligand" || low === "ligands") {
      return { hetflag: true, not: { resn: [...WATER_RESNS, "MSE"] } };
    }
    if (low === "hydrogen" || low === "hydrogens" || low === "h.") {
      return { elem: "H" };
    }
    if (low === "backbone" || low === "bb") {
      return { atom: ["N", "CA", "C", "O"] };
    }
    if (low === "sidechain" || low === "sc") {
      return { hetflag: false, not: { atom: ["N", "CA", "C", "O"] } };
    }

    if (low === "chain" || low === "chains") {
      const args = readArgTokensUntilStop(false);
      if (args.length === 0) throw new SelectionParseError("Expected chain ID after 'chain'");
      const chains = args.flatMap(splitListArg);
      return { chain: chains.length === 1 ? chains[0] : chains };
    }

    if (low === "resi" || low === "resid" || low === "resseq") {
      const args = readArgTokensUntilStop(true);
      if (args.length === 0) throw new SelectionParseError(`Expected residue index after '${tok}'`);
      return { resi: expandResiSpec(args) };
    }

    if (low === "resn" || low === "resname") {
      const args = readArgTokensUntilStop(false);
      if (args.length === 0) throw new SelectionParseError(`Expected residue name after '${tok}'`);
      const resns = args.flatMap(splitListArg).map((s) => s.toUpperCase());
      return { resn: resns.length === 1 ? resns[0] : resns };
    }

    if (low === "name" || low === "atom") {
      const args = readArgTokensUntilStop(false);
      if (args.length === 0) throw new SelectionParseError(`Expected atom name after '${tok}'`);
      const names = args.flatMap(splitListArg).map((s) => s.toUpperCase());
      return { atom: names.length === 1 ? names[0] : names };
    }

    if (low === "elem" || low === "element") {
      const args = readArgTokensUntilStop(false);
      if (args.length === 0) throw new SelectionParseError(`Expected element after '${tok}'`);
      const elems = args.flatMap(splitListArg).map((s) => s.toUpperCase());
      return { elem: elems.length === 1 ? elems[0] : elems };
    }

    // PyMOL slash shorthand: /A, //A, /A/10-20, /A/10-20/CA
    const slashMatch = /^\/{1,3}([A-Za-z0-9*]{1,4})(?:\/([0-9+\-,*]+))?(?:\/([A-Za-z0-9+,*]+))?$/.exec(
      tok
    );
    if (slashMatch) {
      const spec: Record<string, any> = {};
      if (slashMatch[1] && slashMatch[1] !== "*") {
        spec.chain = slashMatch[1];
      }
      if (slashMatch[2] && slashMatch[2] !== "*") {
        spec.resi = expandResiSpec([slashMatch[2]]);
      }
      if (slashMatch[3] && slashMatch[3] !== "*") {
        const names = splitListArg(slashMatch[3]).map((s) => s.toUpperCase());
        spec.atom = names.length === 1 ? names[0] : names;
      }
      return spec;
    }

    // Named selection lookup (case-insensitive)
    const keyLower = tok.toLowerCase();
    const matchKey = Object.keys(ctx.namedSelections).find((k) => k.toLowerCase() === keyLower);
    if (matchKey) {
      return residuesToSpec(ctx.namedSelections[matchKey].residues);
    }

    throw new SelectionParseError(
      `Unknown selection term '${tok}'. Valid selectors: all, protein, ligand, organic, hetatm, water, backbone, sidechain, chain <ID>, resi <range>, resn <name>, name <atom>, elem <sym>, within <d> of <sel>.`
    );
  };

  const result = parseOr();
  if (pos < tokens.length) {
    throw new SelectionParseError(`Unexpected trailing token: '${tokens[pos]}'`);
  }
  return result;
}

export function validateSelectionExpr(
  expr: string,
  ctx: SelectionContext = { namedSelections: {} }
): { ok: true; spec: Record<string, any> } | { ok: false; error: string } {
  try {
    const spec = parseSelectionExpr(expr, ctx);
    return { ok: true, spec };
  } catch (err) {
    return {
      ok: false,
      error: err instanceof Error ? err.message : "Invalid selection expression",
    };
  }
}

function stripOuterBalancedParens(raw: string): string {
  let s = raw.trim();
  while (s.startsWith("(") && s.endsWith(")")) {
    let depth = 0;
    let balanced = true;
    for (let i = 0; i < s.length; i += 1) {
      if (s[i] === "(") depth += 1;
      else if (s[i] === ")") depth -= 1;
      if (depth === 0 && i < s.length - 1) {
        balanced = false;
        break;
      }
    }
    if (!balanced) break;
    s = s.slice(1, -1).trim();
  }
  return s;
}

/**
 * If an expression strictly selects a single chain ID (e.g. `chain A`, `(chain B)`, `/A`, `//C`),
 * return that chain ID; otherwise return null.
 */
export function extractSingleChainTarget(expr: string): string | null {
  const s = stripOuterBalancedParens(expr);
  if (!s) return null;
  const kwMatch = /^chains?\s+([A-Za-z0-9]{1,4})$/i.exec(s);
  if (kwMatch) return kwMatch[1];
  const slashMatch = /^\/{1,3}([A-Za-z0-9]{1,4})$/.exec(s);
  if (slashMatch) return slashMatch[1];
  return null;
}

/**
 * Resolve object-prefixed expressions (`2I0F`, `2I0F and chain A`, `2I0F/A`, `/2I0F//B/10-20`)
 * to the matching loaded session ID and inner selection expression.
 */
export function resolveObjectPrefixExpr(
  rawExpr: string,
  objects: Array<{ sessionId: string; name: string }>,
  activeSessionId?: string
): { targetSid: string | undefined; innerExpr: string; objName?: string } {
  const trimmed = stripOuterBalancedParens(rawExpr);
  if (!trimmed || trimmed.toLowerCase() === "all" || trimmed === "*") {
    return { targetSid: activeSessionId, innerExpr: "all" };
  }

  const sorted = [...objects].sort((a, b) => b.name.length - a.name.length);
  const lowTrimmed = trimmed.toLowerCase();

  const exactObj = sorted.find((o) => o.name.toLowerCase() === lowTrimmed);
  if (exactObj) {
    return {
      targetSid: exactObj.sessionId,
      innerExpr: "all",
      objName: exactObj.name,
    };
  }

  const andMatch = /^\(?([^\s()]+)\)?\s+and\s+(.+)$/i.exec(trimmed);
  if (andMatch) {
    const objNameCand = andMatch[1].toLowerCase();
    const prefixObj = sorted.find((o) => o.name.toLowerCase() === objNameCand);
    if (prefixObj) {
      return {
        targetSid: prefixObj.sessionId,
        innerExpr: andMatch[2].trim(),
        objName: prefixObj.name,
      };
    }
  }

  // `<obj> <sel>` without `and` (e.g. `5FJV chain A`, `5fjv Chain a`): only when the first
  // token is exactly a loaded object name, so plain expressions are never reinterpreted.
  const spaceMatch = /^([^\s()]+)\s+(?!and\b)(.+)$/i.exec(trimmed);
  if (spaceMatch) {
    const objNameCand = spaceMatch[1].toLowerCase();
    const spaceObj = sorted.find((o) => o.name.toLowerCase() === objNameCand);
    if (spaceObj) {
      return {
        targetSid: spaceObj.sessionId,
        innerExpr: spaceMatch[2].trim(),
        objName: spaceObj.name,
      };
    }
  }

  const slashMatch = /^\/?([^/\s()]+)\/+([^\s]+?)(?:\s+and\s+(.+))?$/i.exec(trimmed);
  if (slashMatch) {
    const objNameCand = slashMatch[1].toLowerCase();
    const slashObj = sorted.find((o) => o.name.toLowerCase() === objNameCand);
    if (slashObj) {
      const segs = slashMatch[2].split("/").filter(Boolean);
      const clauses: string[] = [];
      if (segs[0] && segs[0] !== "*") clauses.push(`chain ${segs[0]}`);
      if (segs[1] && segs[1] !== "*") clauses.push(`resi ${segs[1]}`);
      if (segs[2] && segs[2] !== "*") clauses.push(`name ${segs[2]}`);
      if (slashMatch[3] && slashMatch[3].trim()) {
        clauses.push(`(${slashMatch[3].trim()})`);
      }
      return {
        targetSid: slashObj.sessionId,
        innerExpr: clauses.length > 0 ? clauses.join(" and ") : "all",
        objName: slashObj.name,
      };
    }
  }

  return { targetSid: activeSessionId, innerExpr: trimmed };
}

/**
 * Resolve an object or object+single-chain reference such as `2F0A_model`, `2F0A_model/A`,
 * `/2F0A_model//A`, `2F0A_model and chain A`, or `2F0A_model chain A`.
 */
export function resolveObjectChainRef(
  rawToken: string,
  objects: Array<{ sessionId: string; name: string }>
): { sessionId: string; name: string; chain?: string } | null {
  const trimmed = stripOuterBalancedParens(rawToken);
  if (!trimmed) return null;
  const resolved = resolveObjectPrefixExpr(trimmed, objects, undefined);
  if (!resolved.targetSid || !resolved.objName) {
    return null;
  }
  if (resolved.innerExpr === "all") {
    return { sessionId: resolved.targetSid, name: resolved.objName };
  }
  const chain = extractSingleChainTarget(resolved.innerExpr);
  if (chain) {
    return { sessionId: resolved.targetSid, name: resolved.objName, chain };
  }
  throw new SelectionParseError(
    `Expected whole object or single chain (e.g. '${resolved.objName}/A' or '${resolved.objName} and chain A'), got '${rawToken}'`
  );
}

export function extractResidueKeysFromAtoms(atoms: any[]): ResidueKey[] {
  const seen = new Set<string>();
  const out: ResidueKey[] = [];
  for (const a of atoms) {
    const chain = String(a.chain ?? "");
    const seq = Number(a.resi);
    if (!Number.isFinite(seq)) continue;
    const icode = String(a.icode ?? "").trim();
    const key = `${chain}:${seq}:${icode}`;
    if (!seen.has(key)) {
      seen.add(key);
      out.push({ chain, seq, icode });
    }
  }
  return out;
}

/**
 * Build residue/atom export filters from 3Dmol matched atoms vs. all atoms of the model.
 * Full-residue matches omit `atoms`; partial-residue matches (e.g. `backbone`, `name CA`) carry `atoms`.
 */
export function extractSaveResidueFiltersFromAtoms(
  matchedAtoms: any[],
  allModelAtoms?: any[]
): ResidueKey[] {
  const totalByRes = new Map<string, Set<string>>();
  if (allModelAtoms) {
    for (const a of allModelAtoms) {
      const chain = String(a?.chain ?? "");
      const seq = Number(a?.resi);
      if (!Number.isFinite(seq)) continue;
      const icode = String(a?.icode ?? "").trim();
      const resn = String(a?.resn ?? "").trim().toUpperCase();
      const atomName = String(a?.atom ?? "").trim().toUpperCase();
      if (!atomName) continue;
      const key = `${chain}:${seq}:${icode}:${resn}`;
      let set = totalByRes.get(key);
      if (!set) {
        set = new Set<string>();
        totalByRes.set(key, set);
      }
      set.add(atomName);
    }
  }

  const matchedByRes = new Map<
    string,
    { chain: string; seq: number; icode: string; resn: string; atoms: Set<string> }
  >();
  for (const a of matchedAtoms) {
    const chain = String(a?.chain ?? "");
    const seq = Number(a?.resi);
    if (!Number.isFinite(seq)) continue;
    const icode = String(a?.icode ?? "").trim();
    const resn = String(a?.resn ?? "").trim().toUpperCase();
    const atomName = String(a?.atom ?? "").trim().toUpperCase();
    const key = `${chain}:${seq}:${icode}:${resn}`;
    let entry = matchedByRes.get(key);
    if (!entry) {
      entry = { chain, seq, icode, resn, atoms: new Set<string>() };
      matchedByRes.set(key, entry);
    }
    if (atomName) entry.atoms.add(atomName);
  }

  const out: ResidueKey[] = [];
  for (const [key, entry] of matchedByRes.entries()) {
    const fullSet = totalByRes.get(key);
    const isPartial =
      fullSet !== undefined &&
      entry.atoms.size > 0 &&
      entry.atoms.size < fullSet.size;
    out.push({
      chain: entry.chain,
      seq: entry.seq,
      icode: entry.icode,
      ...(entry.resn ? { resn: entry.resn } : {}),
      ...(isPartial ? { atoms: Array.from(entry.atoms) } : {}),
    });
  }
  return out;
}

/** Canonical name of the non-destructive chain copy object, e.g. `5FJV_chain_A`. */
export function chainCopyName(parentName: string, chain: string): string {
  return `${parentName}_chain_${chain}`;
}

/**
 * Chains of `parentSid` that must be skipped at render time because a visible chain copy
 * (`derivedFrom.parentSid === parentSid`) is drawing them. Hidden or deleted copies never occlude.
 */
export function occludedChainsFor(
  parentSid: string,
  objects: Array<{ visible: boolean; derivedFrom?: { parentSid: string; chain: string } }>
): string[] {
  const out = new Set<string>();
  for (const o of objects) {
    if (o.visible && o.derivedFrom && o.derivedFrom.parentSid === parentSid) {
      out.add(o.derivedFrom.chain);
    }
  }
  return Array.from(out).sort();
}
