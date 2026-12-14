import { memo, useEffect, useMemo, useRef, useState } from "react";
import {
  chainResidueKeys,
  deduplicateChains,
  fullySelectedChains,
  nextChainSelection,
} from "../../lib/chainSelection";
import { applySeqDragRange } from "../../lib/pickHighlight";
import { getPymolChainColor } from "../../lib/pymolColors";
import type { EditorChain, ResidueKey, SequenceMode } from "../../types/api";

const COL_W = 11; // px per residue column
const SEQ_OVERSCAN = 32;
const SEQ_VIRTUAL_THRESHOLD = 200;
const CHAIN_LABEL_PX = 64;

export type ChainTokenAction = "rename" | "zoom" | "copy" | "hide" | "show";

export interface SequenceObjectOption {
  sessionId: string;
  name: string;
  baseColor: string;
  chainCount: number;
}

interface SequenceStripProps {
  objectName: string;
  editable: boolean;
  chains: EditorChain[];
  objects: SequenceObjectOption[];
  activeSessionId: string;
  paletteIndex?: number;
  colorByChain?: boolean;
  onSelectObject: (sid: string) => void;
  selectedResidues: ResidueKey[];
  onChangeSelection: (residues: ResidueKey[]) => void;
  onDeleteSelected: () => void;
  onCropSelected: () => void;
  onClearSelection: () => void;
  sequenceMode?: SequenceMode;
  onChangeSequenceMode?: (mode: SequenceMode) => void;
  onChainAction?: (action: ChainTokenAction, chains: string[]) => void;
  /** Residue to bring into view (e.g. after a 3D Pick Atom); `nonce` re-triggers the scroll. */
  focusResidue?: { chain: string; resi: number; icode: string; nonce: number } | null;
}

function keyStr(chain: string, seq: number, icode: string): string {
  return `${chain}:${seq}:${icode || ""}`;
}

const SequenceStrip = memo(function SequenceStrip({
  objectName,
  editable,
  chains,
  objects,
  activeSessionId,
  paletteIndex = 0,
  colorByChain = false,
  onSelectObject,
  selectedResidues,
  onChangeSelection,
  onDeleteSelected,
  onCropSelected,
  onClearSelection,
  sequenceMode = "residues",
  onChangeSequenceMode,
  onChainAction,
  focusResidue = null,
}: SequenceStripProps) {
  const [dragState, setDragState] = useState<{
    chain: string;
    index: number;
    mode: "add" | "remove";
    baseSelection: ResidueKey[];
  } | null>(null);
  const lastClickRef = useRef<{ chain: string; index: number } | null>(null);
  const chainAnchorRef = useRef<string | null>(null);
  const stripRef = useRef<HTMLDivElement | null>(null);
  const scrollRafRef = useRef<number | null>(null);
  const [viewport, setViewport] = useState<{ left: number; width: number }>({ left: 0, width: 1200 });
  const [chainMenu, setChainMenu] = useState<{ x: number; y: number; chains: string[] } | null>(null);

  useEffect(() => {
    const el = stripRef.current;
    if (!el) return;
    const updateSize = () => {
      const w = el.clientWidth || 1200;
      setViewport((prev) => (prev.width === w ? prev : { left: el.scrollLeft, width: w }));
    };
    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(el);
    return () => {
      ro.disconnect();
      if (scrollRafRef.current !== null) {
        cancelAnimationFrame(scrollRafRef.current);
      }
    };
  }, [objects.length, sequenceMode]);

  const handleStripScroll = () => {
    const el = stripRef.current;
    if (!el || scrollRafRef.current !== null) return;
    scrollRafRef.current = requestAnimationFrame(() => {
      scrollRafRef.current = null;
      const node = stripRef.current;
      if (!node) return;
      const nextLeft = node.scrollLeft;
      const nextWidth = node.clientWidth || 1200;
      setViewport((prev) =>
        Math.abs(prev.left - nextLeft) < COL_W * 4 && prev.width === nextWidth
          ? prev
          : { left: nextLeft, width: nextWidth }
      );
    });
  };

  useEffect(() => {
    if (!chainMenu) return;
    const close = () => setChainMenu(null);
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", close);
    };
  }, [chainMenu]);

  const uniqueChains = useMemo(() => deduplicateChains(chains), [chains]);

  // PyMOL-style: scroll the picked residue into view. Columns are virtualized, so compute the
  // position from the residue index instead of relying on a rendered DOM node.
  // Each pick (nonce) scrolls at most once: later `chains` changes (edits, undo, recolor) must not
  // yank the strip back to an old pick. `chains` stays a dependency only so a pick whose residue
  // is not rendered yet (e.g. the active object switches in the same click) still lands once.
  const focusHandledNonceRef = useRef<number | null>(null);
  useEffect(() => {
    const el = stripRef.current;
    if (!focusResidue || !el || sequenceMode !== "residues") return;
    if (focusHandledNonceRef.current === focusResidue.nonce) return;
    const chainIdx = uniqueChains.findIndex((c) => c.name === focusResidue.chain);
    if (chainIdx < 0) return;
    const resIdx = uniqueChains[chainIdx].residues.findIndex(
      (r) => r.seq === focusResidue.resi && (r.icode || "") === (focusResidue.icode || "")
    );
    if (resIdx < 0) return;
    focusHandledNonceRef.current = focusResidue.nonce;
    let left = el.scrollLeft;
    let top = el.scrollTop;
    const colLeft = CHAIN_LABEL_PX + resIdx * COL_W;
    if (colLeft < el.scrollLeft + CHAIN_LABEL_PX || colLeft + COL_W > el.scrollLeft + el.clientWidth) {
      left = Math.max(0, colLeft - el.clientWidth / 2);
    }
    const row = Array.from(el.querySelectorAll<HTMLElement>("[data-seq-chain]")).find(
      (n) => n.dataset.seqChain === focusResidue.chain
    );
    if (row) {
      const rowTop = row.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
      if (rowTop < el.scrollTop || rowTop + row.offsetHeight > el.scrollTop + el.clientHeight) {
        top = Math.max(0, rowTop - 4);
      }
    }
    if (left !== el.scrollLeft || top !== el.scrollTop) {
      el.scrollTo({ left, top, behavior: "smooth" });
    }
  }, [focusResidue, uniqueChains, sequenceMode]);

  const selectedSet = useMemo(() => {
    const s = new Set<string>();
    for (const r of selectedResidues) {
      s.add(keyStr(r.chain, r.seq, r.icode));
    }
    return s;
  }, [selectedResidues]);

  useEffect(() => {
    if (!dragState) return;
    const endDrag = () => setDragState(null);
    window.addEventListener("mouseup", endDrag);
    return () => window.removeEventListener("mouseup", endDrag);
  }, [dragState]);

  const activeObjMeta = objects.find((o) => o.sessionId === activeSessionId);

  const buildChainRange = (chainObj: EditorChain, idxA: number, idxB: number): ResidueKey[] => {
    const lo = Math.min(idxA, idxB);
    const hi = Math.max(idxA, idxB);
    return chainObj.residues.slice(lo, hi + 1).map((r) => ({
      chain: chainObj.name,
      seq: r.seq,
      icode: r.icode,
    }));
  };

  // PyMOL-style direct toggle selection: no Ctrl needed.
  // Clicking an unselected residue adds it (and dragging extends an additive range);
  // clicking an already-selected residue removes it (and dragging removes a range).
  const handleMouseDown = (
    e: React.MouseEvent,
    chainObj: EditorChain,
    idx: number
  ) => {
    e.preventDefault();
    const res = chainObj.residues[idx];
    const k = keyStr(chainObj.name, res.seq, res.icode);
    const alreadySelected = selectedSet.has(k);

    if (e.shiftKey && lastClickRef.current && lastClickRef.current.chain === chainObj.name) {
      const rangeItems = buildChainRange(chainObj, lastClickRef.current.index, idx);
      onChangeSelection(applySeqDragRange(selectedResidues, rangeItems, "add"));
      lastClickRef.current = { chain: chainObj.name, index: idx };
      return;
    }

    const mode: "add" | "remove" = alreadySelected ? "remove" : "add";
    const baseSelection = selectedResidues;
    const singleItem: ResidueKey[] = [{ chain: chainObj.name, seq: res.seq, icode: res.icode }];
    setDragState({ chain: chainObj.name, index: idx, mode, baseSelection });
    lastClickRef.current = { chain: chainObj.name, index: idx };
    onChangeSelection(applySeqDragRange(baseSelection, singleItem, mode));
  };

  const handleMouseEnter = (chainObj: EditorChain, idx: number) => {
    if (!dragState || dragState.chain !== chainObj.name) return;
    const rangeItems = buildChainRange(chainObj, dragState.index, idx);
    onChangeSelection(applySeqDragRange(dragState.baseSelection, rangeItems, dragState.mode));
  };

  const chainOrder = uniqueChains.map((c) => c.name);
  const selectedChains = fullySelectedChains(uniqueChains, selectedResidues);

  const handleChainClick = (e: React.MouseEvent, chainId: string) => {
    e.preventDefault();
    const next = nextChainSelection(
      selectedChains,
      chainId,
      chainOrder,
      { ctrl: e.ctrlKey || e.metaKey, shift: e.shiftKey },
      chainAnchorRef.current
    );
    chainAnchorRef.current = next.anchor;
    const nextSet = new Set(next.selection);
    const prevFullSet = new Set(selectedChains);
    // Preserve any partial residue selections on chains that were neither fully selected nor toggled off.
    const preservedPartial = selectedResidues.filter(
      (r) => r.chain !== chainId && !prevFullSet.has(r.chain) && !nextSet.has(r.chain)
    );
    onChangeSelection([...preservedPartial, ...chainResidueKeys(uniqueChains, next.selection)]);
  };

  const handleChainContext = (e: React.MouseEvent, chainId: string) => {
    e.preventDefault();
    let target = selectedChains;
    if (!selectedChains.includes(chainId)) {
      target = [chainId];
      chainAnchorRef.current = chainId;
      onChangeSelection(chainResidueKeys(uniqueChains, target));
    }
    setChainMenu({ x: e.clientX, y: e.clientY, chains: target });
  };

  const modeToggle = onChangeSequenceMode ? (
    <span className="inline-flex overflow-hidden rounded border border-[#362b24]" data-testid="seq-mode-toggle">
      {(["residues", "chains"] as SequenceMode[]).map((m) => (
        <button
          key={m}
          type="button"
          data-testid={`seq-mode-${m}`}
          onClick={() => onChangeSequenceMode(m)}
          title={m === "residues" ? "Show residue codes" : "Show PyMOL-style chain identifiers"}
          className={`px-1.5 py-0.5 text-[10px] font-semibold ${
            sequenceMode === m ? "bg-[#8c5a32] text-[#f2eae4]" : "bg-[#201a16] text-[#b0a195] hover:text-[#f2eae4]"
          }`}
        >
          {m === "residues" ? "Residues" : "Chains"}
        </button>
      ))}
    </span>
  ) : null;

  if (objects.length === 0) {
    return (
      <div
        data-testid="seq-strip"
        className="border-b border-[#362b24] bg-[#120e0c] px-3 py-1.5 font-mono text-[11px] text-[#7c6d62]"
      >
        SEQ — Load a PDB/mmCIF structure to inspect chains and select residues.
      </div>
    );
  }

  return (
    <div
      ref={stripRef}
      data-testid="seq-strip"
      onScroll={handleStripScroll}
      onMouseUp={() => setDragState(null)}
      onMouseLeave={() => setDragState(null)}
      className="max-h-[132px] overflow-auto border-b border-[#362b24] bg-[#120e0c] px-3 py-1.5 font-mono text-[11px] select-none"
    >
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[10px] text-[#7c6d62]">
        <div className="flex items-center gap-1.5">
          <span>SEQ:</span>
          {modeToggle}
          {activeObjMeta && (
            <span
              className="inline-block h-2 w-2 shrink-0 rounded-full border border-white/20"
              style={{ backgroundColor: activeObjMeta.baseColor }}
            />
          )}
          {objects.length >= 2 ? (
            <select
              value={activeSessionId}
              onChange={(e) => onSelectObject(e.target.value)}
              title="Switch active object sequence"
              className="border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#f2eae4] focus:border-[#c68b59] focus:outline-none"
            >
              {objects.map((o) => (
                <option key={o.sessionId} value={o.sessionId}>
                  {o.name} ({o.chainCount} ch)
                </option>
              ))}
            </select>
          ) : (
            <span className="font-semibold text-[#f2eae4]">{objectName}</span>
          )}
          <span className="text-[#7c6d62]">
            {sequenceMode === "chains"
              ? "(click chain to toggle / Shift+click range / right-click menu / Esc or Clear to reset)"
              : "(click or drag to toggle / Shift+click range / Esc or Clear to reset)"}
          </span>
        </div>

        {selectedResidues.length > 0 && (
          <div className="flex items-center gap-1.5">
            <span className="text-[#d9a06c] font-semibold">
              {selectedResidues.length} residue(s) in (sele)
            </span>
            <button
              type="button"
              disabled={!editable}
              onClick={onDeleteSelected}
              title="Delete selected residues (Del)"
              className="border border-[#b84a39]/60 bg-[#3a1814] px-1.5 py-0.5 text-[10px] font-semibold text-[#f2eae4] hover:bg-[#9e3b2c] disabled:opacity-40"
            >
              Delete Selected
            </button>
            <button
              type="button"
              disabled={!editable}
              onClick={onCropSelected}
              title="Copy selected residues into a new object (keeps parent intact)"
              className="border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] font-medium text-[#f2eae4] hover:border-[#c68b59] disabled:opacity-40"
            >
              Copy to Object
            </button>
            <button
              type="button"
              onClick={onClearSelection}
              title="Clear selection (Esc)"
              className="border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] text-[#b0a195] hover:border-[#c68b59] hover:text-[#f2eae4]"
            >
              Clear
            </button>
          </div>
        )}
      </div>

      {sequenceMode === "chains" ? (
        uniqueChains.length === 0 ? (
          <div className="py-1 text-[10px] text-[#7c6d62]" data-testid="seq-chain-tokens">
            No chains in {objectName}.
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-1 py-0.5" data-testid="seq-chain-tokens">
            <span className="mr-1 text-[11px] font-bold text-[#b0a195]">/{objectName}//</span>
            {uniqueChains.map((ch) => {
              const color = getPymolChainColor(ch.name, colorByChain ? paletteIndex : 0);
              const isSel = selectedChains.includes(ch.name);
              const poly = ch.residues.filter((r) => !r.het && !r.water).length;
              const other = ch.residues.length - poly;
              return (
                <button
                  key={ch.name}
                  type="button"
                  data-testid={`seq-chain-token-${ch.name}`}
                  data-selected={isSel ? "true" : "false"}
                  title={`Chain ${ch.name}: ${poly} residue(s)${other ? ` + ${other} het/water` : ""} — click to toggle selection, right-click for actions`}
                  onMouseDown={(e) => e.button === 0 && handleChainClick(e, ch.name)}
                  onContextMenu={(e) => handleChainContext(e, ch.name)}
                  className={`min-w-[26px] rounded border px-1.5 py-0.5 text-center text-[11px] font-bold leading-4 ${
                    isSel ? "border-[#f2eae4] text-[#0e0b0a]" : "border-transparent text-[#0e0b0a] opacity-85 hover:opacity-100"
                  }`}
                  style={{ backgroundColor: color, boxShadow: isSel ? "0 0 0 2px rgba(242,234,228,0.55)" : undefined }}
                >
                  {ch.name}
                </button>
              );
            })}
            {chainMenu && onChainAction && (
              <div
                data-testid="seq-chain-menu"
                onMouseDown={(e) => e.stopPropagation()}
                className="fixed z-50 min-w-[200px] rounded border border-[#362b24] bg-[#161210] py-1 font-sans text-[11px] text-[#f2eae4] shadow-xl"
                style={{ left: chainMenu.x, top: chainMenu.y }}
              >
                <div className="px-3 pb-1 text-[10px] text-[#7c6d62]">Chain {chainMenu.chains.join(", ")}</div>
                {(
                  [
                    ["rename", "Rename / Swap Chains…", !editable],
                    ["zoom", "Zoom to Chain", false],
                    ["copy", "Copy Chain as Object", !editable],
                    ["hide", "Hide", false],
                    ["show", "Show", false],
                  ] as Array<[ChainTokenAction, string, boolean]>
                ).map(([action, label, disabled]) => (
                  <button
                    key={action}
                    type="button"
                    disabled={disabled}
                    data-testid={`seq-chain-menu-${action}`}
                    onClick={() => {
                      const target = chainMenu.chains;
                      setChainMenu(null);
                      onChainAction(action, target);
                    }}
                    className="block w-full px-3 py-1 text-left hover:bg-[#8c5a32] disabled:opacity-40 disabled:hover:bg-transparent"
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )
      ) : uniqueChains.length === 0 ? (
        <div className="py-1 text-[10px] text-[#7c6d62]">
          No polymer sequence rows in {objectName} (view-only format).
        </div>
      ) : (
        <div className="space-y-1">
          {uniqueChains.map((ch) => {
            const totalRes = ch.residues.length;
            const virtualize = totalRes > SEQ_VIRTUAL_THRESHOLD;
            const rawStart = virtualize
              ? Math.floor(Math.max(0, viewport.left - CHAIN_LABEL_PX) / COL_W)
              : 0;
            const visCount = virtualize ? Math.ceil(Math.max(320, viewport.width) / COL_W) : totalRes;
            const startIdx = virtualize ? Math.max(0, rawStart - SEQ_OVERSCAN) : 0;
            const endIdx = virtualize ? Math.min(totalRes, rawStart + visCount + SEQ_OVERSCAN) : totalRes;
            const visibleResidues = virtualize ? ch.residues.slice(startIdx, endIdx) : ch.residues;
            const trackStyle = virtualize
              ? { width: totalRes * COL_W, position: "relative" as const }
              : undefined;
            const offsetStyle =
              virtualize && startIdx > 0
                ? { transform: `translateX(${startIdx * COL_W}px)` }
                : undefined;

            return (
              <div key={ch.name} data-seq-chain={ch.name} className="flex items-start gap-2 whitespace-nowrap">
                <span
                  className="inline-block w-14 shrink-0 pt-3 text-[11px] font-bold"
                  style={{
                    color: colorByChain
                      ? getPymolChainColor(ch.name, paletteIndex)
                      : activeObjMeta?.baseColor || "#c68b59",
                  }}
                >
                  /{ch.name}
                </span>
                <div className="inline-flex flex-col" style={trackStyle}>
                  <div style={offsetStyle}>
                    {/* Ruler */}
                    <div className="flex text-[9px] leading-none text-[#7c6d62]">
                      {visibleResidues.map((res, localIdx) => {
                        const idx = startIdx + localIdx;
                        const showNum = idx === 0 || (res.seq % 10 === 0 && !res.water);
                        const lbl = showNum ? String(res.seq) : "";
                        return (
                          <span
                            key={`rul-${idx}`}
                            className="inline-block w-[11px] overflow-visible text-left"
                          >
                            {lbl}
                          </span>
                        );
                      })}
                    </div>
                    {/* Sequence Letters */}
                    <div className="flex">
                      {visibleResidues.map((res, localIdx) => {
                        const idx = startIdx + localIdx;
                        const isSel = selectedSet.has(keyStr(ch.name, res.seq, res.icode));
                        const cls = isSel
                          ? "bg-[#8c5a32] text-[#f2eae4]"
                          : res.water
                            ? "text-sky-400/70 hover:bg-[#2b231e]"
                            : res.het
                              ? "text-amber-300 hover:bg-[#2b231e]"
                              : "text-[#f2eae4] hover:bg-[#2b231e]";
                        return (
                          <span
                            key={`${ch.name}-${res.seq}-${res.icode}-${idx}`}
                            title={`${ch.name}:${res.resn} ${res.seq}${res.icode}`}
                            onMouseDown={(e) => handleMouseDown(e, ch, idx)}
                            onMouseEnter={() => handleMouseEnter(ch, idx)}
                            className={`inline-block w-[11px] cursor-pointer text-center leading-4 ${cls}`}
                          >
                            {res.code}
                          </span>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
});

export default SequenceStrip;
