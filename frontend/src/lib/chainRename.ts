/** Pure validation and formatting helpers for atomic Fovea 3D chain renaming & swapping. */

export const CHAIN_TARGET_RE = /^[A-Za-z0-9]$/;

export interface ChainRenameValidation {
  mapping: Record<string, string>;
  errors: Record<string, string>;
  changed: boolean;
  ok: boolean;
}

export function validateChainRenameDraft(
  chainNames: string[],
  draft: Record<string, string>
): ChainRenameValidation {
  const final: Record<string, string> = {};
  const errors: Record<string, string> = {};
  const counts = new Map<string, string[]>();

  for (const ch of chainNames) {
    const raw = draft[ch] ?? ch;
    const t = raw.trim();
    final[ch] = t;
    if (!t) {
      errors[ch] = "Chain ID required";
      continue;
    }
    if (t !== ch && !CHAIN_TARGET_RE.test(t)) {
      errors[ch] = "Use 1 letter or digit";
      continue;
    }
    const list = counts.get(t) || [];
    list.push(ch);
    counts.set(t, list);
  }

  for (const [targetId, holders] of counts.entries()) {
    if (holders.length > 1) {
      for (const ch of holders) {
        if (!errors[ch]) {
          errors[ch] = `Duplicate ID '${targetId}'`;
        }
      }
    }
  }

  const mapping: Record<string, string> = {};
  for (const ch of chainNames) {
    if (final[ch] && final[ch] !== ch) {
      mapping[ch] = final[ch];
    }
  }

  return {
    mapping,
    errors,
    changed: Object.keys(mapping).length > 0,
    ok: Object.keys(errors).length === 0,
  };
}

export function swapDraftChains(
  draft: Record<string, string>,
  chainNames: string[],
  a: string,
  b: string
): Record<string, string> {
  const next: Record<string, string> = {};
  for (const ch of chainNames) {
    next[ch] = (draft[ch] ?? ch).trim() || ch;
  }
  if (!a || !b || a === b || !(a in next) || !(b in next)) {
    return next;
  }
  const tmp = next[a];
  next[a] = next[b];
  next[b] = tmp;
  return next;
}

export function describeChainMapping(mapping: Record<string, string>): string {
  const m: Record<string, string> = {};
  for (const [k, v] of Object.entries(mapping)) {
    if (k !== v) m[k] = v;
  }
  const seen = new Set<string>();
  const parts: string[] = [];
  for (const start of Object.keys(m).sort()) {
    if (seen.has(start)) continue;
    const chain = [start];
    seen.add(start);
    let cur = m[start];
    while (cur in m && !seen.has(cur)) {
      chain.push(cur);
      seen.add(cur);
      cur = m[cur];
    }
    if (cur === start && chain.length === 2) {
      parts.push(`${chain[0]}<->${chain[1]}`);
    } else if (cur === start) {
      parts.push([...chain, start].join("->"));
    } else {
      parts.push([...chain, cur].join("->"));
    }
  }
  return parts.join(", ");
}

export function remapDerivedChain(chain: string, mapping: Record<string, string>): string {
  return mapping[chain] ?? chain;
}
