import { useMemo, useRef, useState } from "react";
import { getPymolChainColor } from "../../lib/pymolColors";
import type { EditorChain, ResidueKey } from "../../types/api";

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
}

function keyStr(chain: string, seq: number, icode: string): string {
  return `${chain}:${seq}:${icode || ""}`;
}

export default function SequenceStrip({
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
}: SequenceStripProps) {
  const [dragStart, setDragStart] = useState<{ chain: string; index: number } | null>(null);
  const lastClickRef = useRef<{ chain: string; index: number } | null>(null);

  const selectedSet = useMemo(() => {
    const s = new Set<string>();
    for (const r of selectedResidues) {
      s.add(keyStr(r.chain, r.seq, r.icode));
    }
    return s;
  }, [selectedResidues]);

  const activeObjMeta = objects.find((o) => o.sessionId === activeSessionId);

  const selectRange = (chainObj: EditorChain, idxA: number, idxB: number, additive: boolean) => {
    const lo = Math.min(idxA, idxB);
    const hi = Math.max(idxA, idxB);
    const rangeItems: ResidueKey[] = chainObj.residues.slice(lo, hi + 1).map((r) => ({
      chain: chainObj.name,
      seq: r.seq,
      icode: r.icode,
    }));

    if (!additive) {
      onChangeSelection(rangeItems);
      return;
    }

    const map = new Map<string, ResidueKey>();
    for (const r of selectedResidues) {
      map.set(keyStr(r.chain, r.seq, r.icode), r);
    }
    for (const r of rangeItems) {
      map.set(keyStr(r.chain, r.seq, r.icode), r);
    }
    onChangeSelection(Array.from(map.values()));
  };

  const handleMouseDown = (
    e: React.MouseEvent,
    chainObj: EditorChain,
    idx: number
  ) => {
    e.preventDefault();
    const res = chainObj.residues[idx];
    const k = keyStr(chainObj.name, res.seq, res.icode);

    if (e.shiftKey && lastClickRef.current && lastClickRef.current.chain === chainObj.name) {
      selectRange(chainObj, lastClickRef.current.index, idx, e.ctrlKey || e.metaKey);
      return;
    }

    if (e.ctrlKey || e.metaKey) {
      const next = selectedSet.has(k)
        ? selectedResidues.filter((r) => keyStr(r.chain, r.seq, r.icode) !== k)
        : [...selectedResidues, { chain: chainObj.name, seq: res.seq, icode: res.icode }];
      onChangeSelection(next);
      lastClickRef.current = { chain: chainObj.name, index: idx };
      return;
    }

    setDragStart({ chain: chainObj.name, index: idx });
    lastClickRef.current = { chain: chainObj.name, index: idx };
    onChangeSelection([{ chain: chainObj.name, seq: res.seq, icode: res.icode }]);
  };

  const handleMouseEnter = (chainObj: EditorChain, idx: number) => {
    if (!dragStart || dragStart.chain !== chainObj.name) return;
    selectRange(chainObj, dragStart.index, idx, false);
  };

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
      data-testid="seq-strip"
      onMouseUp={() => setDragStart(null)}
      onMouseLeave={() => setDragStart(null)}
      className="max-h-[132px] overflow-auto border-b border-[#362b24] bg-[#120e0c] px-3 py-1.5 font-mono text-[11px] select-none"
    >
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[10px] text-[#7c6d62]">
        <div className="flex items-center gap-1.5">
          <span>SEQ:</span>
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
            (click / drag / Shift+click / Ctrl+click to select)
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
              title="Crop selection to a new object"
              className="border border-[#362b24] bg-[#201a16] px-1.5 py-0.5 text-[10px] font-medium text-[#f2eae4] hover:border-[#c68b59] disabled:opacity-40"
            >
              Crop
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

      {chains.length === 0 ? (
        <div className="py-1 text-[10px] text-[#7c6d62]">
          No polymer sequence rows in {objectName} (view-only format).
        </div>
      ) : (
        <div className="space-y-1">
          {chains.map((ch) => (
            <div key={ch.name} className="flex items-start gap-2 whitespace-nowrap">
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
              <div className="inline-flex flex-col">
                {/* Ruler */}
                <div className="flex text-[9px] leading-none text-[#7c6d62]">
                  {ch.residues.map((res, idx) => {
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
                  {ch.residues.map((res, idx) => {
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
          ))}
        </div>
      )}
    </div>
  );
}
