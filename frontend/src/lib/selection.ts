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

    if (low === "all" || tok === "*") return {};
    if (low === "protein" || low === "polymer") {
      return { hetflag: false };
    }
    if (low === "water" || low === "waters" || low === "solvent") {
      return { resn: ["HOH", "WAT", "DOD"] };
    }
    if (low === "hetatm" || low === "organic" || low === "ligand" || low === "ligands") {
      return { hetflag: true, not: { resn: ["HOH", "WAT", "DOD", "MSE"] } };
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

    // Named selection lookup (case-insensitive)
    const keyLower = tok.toLowerCase();
    const matchKey = Object.keys(ctx.namedSelections).find((k) => k.toLowerCase() === keyLower);
    if (matchKey) {
      return residuesToSpec(ctx.namedSelections[matchKey].residues);
    }

    throw new SelectionParseError(`Unknown selection term: '${tok}'`);
  };

  const result = parseOr();
  if (pos < tokens.length) {
    throw new SelectionParseError(`Unexpected trailing token: '${tokens[pos]}'`);
  }
  return result;
}

export function extractResidueKeysFromAtoms(atoms: any[]): ResidueKey[] {
  const seen = new Set<string>();
  const out: ResidueKey[] = [];
  for (const a of atoms) {
    const chain = String(a.chain ?? "");
    const seq = Number(a.resi);
    if (!Number.isFinite(seq)) continue;
    const key = `${chain}:${seq}`;
    if (!seen.has(key)) {
      seen.add(key);
      out.push({ chain, seq, icode: "" });
    }
  }
  return out;
}
