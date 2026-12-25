import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Bookmark, ChevronDown } from "lucide-react";

interface ScenesPopoverProps {
  sceneNames: string[];
  onSave: (name: string) => void;
  onRestore: (name: string) => void;
  onDelete: (name: string) => void;
  onError: (msg: string) => void;
  triggerClassName: string;
  activeClassName: string;
  idleClassName: string;
}

export default function ScenesPopover({
  sceneNames,
  onSave,
  onRestore,
  onDelete,
  onError,
  triggerClassName,
  activeClassName,
  idleClassName,
}: ScenesPopoverProps) {
  const [open, setOpen] = useState(false);
  const [draftName, setDraftName] = useState("");
  const [coords, setCoords] = useState<{ top: number; left: number; maxHeight?: number }>({
    top: 0,
    left: 0,
  });
  const btnRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const updatePosition = useCallback(() => {
    const btn = btnRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const menuRect = menuRef.current?.getBoundingClientRect();
    const menuW = Math.min(menuRect?.width || 240, window.innerWidth - 16);
    const menuH = menuRect?.height || 220;

    let top = rect.bottom + 4;
    let maxHeight: number | undefined;
    if (top + menuH > window.innerHeight - 8 && rect.top - menuH - 4 >= 8) {
      top = rect.top - menuH - 4;
    } else if (top + menuH > window.innerHeight - 8) {
      maxHeight = Math.max(120, window.innerHeight - top - 8);
    }

    const left = Math.min(Math.max(8, rect.left), Math.max(8, window.innerWidth - menuW - 8));
    setCoords({ top, left, maxHeight });
  }, []);

  useLayoutEffect(() => {
    if (!open) return;
    updatePosition();
    const raf = requestAnimationFrame(updatePosition);
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [open, updatePosition, sceneNames.length]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (
        target &&
        btnRef.current &&
        !btnRef.current.contains(target) &&
        (!menuRef.current || !menuRef.current.contains(target))
      ) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    const onBlur = () => setOpen(false);
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    window.addEventListener("blur", onBlur);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("blur", onBlur);
    };
  }, [open]);

  return (
    <div className="relative inline-flex shrink-0">
      <button
        ref={btnRef}
        type="button"
        data-testid="scenes-toggle-btn"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((v) => !v)}
        title="Save, restore, or delete named camera scenes"
        className={`${triggerClassName} ${open ? activeClassName : idleClassName}`}
      >
        <Bookmark className="h-3.5 w-3.5 shrink-0" />
        <span className="@max-[1200px]:hidden">Scenes</span>
        {sceneNames.length > 0 && (
          <span className="rounded bg-raised px-1 font-mono text-[10px] tabular-nums text-ink-2">
            {sceneNames.length}
          </span>
        )}
        <ChevronDown className="h-3 w-3 shrink-0 opacity-70 @max-[1200px]:hidden" />
      </button>

      {open &&
        createPortal(
          <div
            ref={menuRef}
            data-testid="scenes-popover"
            role="dialog"
            aria-label="Saved scenes"
            style={{
              position: "fixed",
              top: coords.top,
              left: coords.left,
              maxHeight: coords.maxHeight,
              zIndex: 9999,
            }}
            onMouseDown={(e) => e.stopPropagation()}
            className="w-60 max-w-[calc(100vw-16px)] overflow-y-auto rounded-[var(--radius-md)] border border-hairline bg-panel p-2 text-[11px] shadow-[var(--shadow-float)]"
          >
            <form
              className="flex items-center gap-1"
              onSubmit={(e) => {
                e.preventDefault();
                const taken = new Set(sceneNames);
                let n = 1;
                while (taken.has(`scene_${n}`)) n += 1;
                const fallback = `scene_${n}`;
                try {
                  onSave(draftName.trim() || fallback);
                  setDraftName("");
                } catch (err) {
                  onError(err instanceof Error ? err.message : "Failed to save scene");
                }
              }}
            >
              <input
                type="text"
                data-testid="scene-name-input"
                value={draftName}
                onChange={(e) => setDraftName(e.target.value)}
                placeholder="Scene name…"
                className="h-7 min-w-0 flex-1 rounded-[var(--radius-sm)] bg-well px-2 text-[11px] text-ink ring-1 ring-inset ring-hairline placeholder:text-ink-3 focus:outline-none focus:ring-copper-md"
              />
              <button
                type="submit"
                className="h-7 shrink-0 rounded-[var(--radius-sm)] bg-copper-wash px-2 text-[11px] font-medium text-copper-hi hover:bg-copper/25"
              >
                Save
              </button>
            </form>
            {sceneNames.length === 0 ? (
              <p className="mt-2 text-[10px] text-ink-3">No saved scenes yet.</p>
            ) : (
              <div className="mt-2 max-h-44 space-y-1 overflow-y-auto">
                {sceneNames.map((name) => (
                  <div
                    key={name}
                    className="flex items-center justify-between gap-1 rounded bg-raised/70 px-1.5 py-1"
                  >
                    <button
                      type="button"
                      onClick={() => {
                        try {
                          onRestore(name);
                          setOpen(false);
                        } catch (err) {
                          onError(err instanceof Error ? err.message : "Failed to restore scene");
                        }
                      }}
                      className="min-w-0 flex-1 truncate text-left text-ink hover:text-copper-hi"
                      title={`Restore scene '${name}'`}
                    >
                      {name}
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete scene ${name}`}
                      onClick={() => {
                        try {
                          onDelete(name);
                        } catch (err) {
                          onError(err instanceof Error ? err.message : "Failed to delete scene");
                        }
                      }}
                      className="px-1 text-ink-3 hover:text-danger"
                    >
                      ×
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>,
          document.body
        )}
    </div>
  );
}
