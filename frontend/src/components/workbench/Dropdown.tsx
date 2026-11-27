import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

export interface DropdownItem {
  id?: string;
  label?: string;
  shortcut?: string;
  swatch?: string;
  disabled?: boolean;
  danger?: boolean;
  divider?: boolean;
  header?: string;
  children?: DropdownItem[];
  onClick?: () => void;
}

interface DropdownProps {
  trigger: ReactNode;
  items: DropdownItem[];
  align?: "left" | "right";
  triggerClassName?: string;
  title?: string;
}

export default function Dropdown({
  trigger,
  items,
  align = "left",
  triggerClassName = "",
  title,
}: DropdownProps) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number; maxHeight?: number }>({
    top: 0,
    left: 0,
  });
  const [activeSubIdx, setActiveSubIdx] = useState<number | null>(null);
  const [subCoords, setSubCoords] = useState<{ top: number; left: number; maxHeight?: number }>({
    top: 0,
    left: 0,
  });
  const btnRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const submenuRef = useRef<HTMLDivElement | null>(null);

  const openSubmenuAt = useCallback((idx: number, rowEl: HTMLElement | null) => {
    if (!rowEl) return;
    const rowRect = rowEl.getBoundingClientRect();
    const subW = 195;
    let left = rowRect.right + 2;
    if (left + subW > window.innerWidth - 8) {
      left = Math.max(8, rowRect.left - subW - 2);
    }
    const maxHeight = Math.max(140, window.innerHeight - 16);
    const estH = 230;
    const top = Math.min(Math.max(8, rowRect.top), Math.max(8, window.innerHeight - estH - 8));
    setSubCoords({ top, left, maxHeight });
    setActiveSubIdx(idx);
  }, []);

  const updatePosition = useCallback(() => {
    const btn = btnRef.current;
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const menuRect = menuRef.current?.getBoundingClientRect();
    const menuW = menuRect?.width || 215;
    const menuH = menuRect?.height || 260;

    let top = rect.bottom + 2;
    let maxHeight: number | undefined;
    if (top + menuH > window.innerHeight - 8 && rect.top - menuH - 2 >= 8) {
      top = rect.top - menuH - 2;
    } else if (top + menuH > window.innerHeight - 8) {
      maxHeight = Math.max(120, window.innerHeight - top - 8);
    }

    let left = align === "right" ? rect.right - menuW : rect.left;
    left = Math.min(Math.max(8, left), Math.max(8, window.innerWidth - menuW - 8));

    setCoords({ top, left, maxHeight });
  }, [align]);

  useLayoutEffect(() => {
    if (!open) {
      setActiveSubIdx(null);
      return;
    }
    updatePosition();
    const raf = requestAnimationFrame(updatePosition);
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [open, updatePosition]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (
        target &&
        btnRef.current &&
        !btnRef.current.contains(target) &&
        (!menuRef.current || !menuRef.current.contains(target)) &&
        (!submenuRef.current || !submenuRef.current.contains(target))
      ) {
        setOpen(false);
        setActiveSubIdx(null);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        setActiveSubIdx(null);
      }
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const activeSubItems =
    activeSubIdx !== null && items[activeSubIdx]?.children ? items[activeSubIdx].children! : null;

  return (
    <div className="relative inline-block">
      <button
        ref={btnRef}
        type="button"
        title={title}
        onClick={() => setOpen((v) => !v)}
        className={triggerClassName}
      >
        {trigger}
      </button>

      {open &&
        createPortal(
          <>
            <div
              ref={menuRef}
              style={{
                position: "fixed",
                top: coords.top,
                left: coords.left,
                maxHeight: coords.maxHeight,
                zIndex: 9999,
              }}
              className="min-w-[215px] overflow-y-auto border border-[#4a3b31] bg-[#201a16] py-1 shadow-2xl"
            >
              {items.map((item, idx) => {
                if (item.divider) {
                  return <div key={`div-${idx}`} className="my-1 border-t border-[#362b24]" />;
                }
                if (item.header) {
                  return (
                    <div
                      key={`hdr-${idx}`}
                      className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-[#7c6d62]"
                    >
                      {item.header}
                    </div>
                  );
                }
                const hasChildren = Boolean(item.children && item.children.length > 0);
                const isSubOpen = activeSubIdx === idx;
                return (
                  <button
                    key={item.id || `${item.label}-${idx}`}
                    data-testid={item.id}
                    type="button"
                    disabled={item.disabled}
                    onMouseEnter={(e) => {
                      if (hasChildren && !item.disabled) {
                        openSubmenuAt(idx, e.currentTarget);
                      } else {
                        setActiveSubIdx(null);
                      }
                    }}
                    onClick={(e) => {
                      if (item.disabled) return;
                      if (hasChildren) {
                        if (isSubOpen) {
                          setActiveSubIdx(null);
                        } else {
                          openSubmenuAt(idx, e.currentTarget);
                        }
                        return;
                      }
                      setOpen(false);
                      setActiveSubIdx(null);
                      item.onClick?.();
                    }}
                    className={`flex w-full items-center justify-between gap-3 px-2.5 py-1 text-left text-[12px] transition ${
                      item.disabled
                        ? "cursor-not-allowed text-[#7c6d62]/60"
                        : item.danger
                          ? "text-[#e06c58] hover:bg-[#3a1814] hover:text-[#f2eae4]"
                          : isSubOpen
                            ? "bg-[#2b231e] text-[#f2eae4]"
                            : "text-[#f2eae4] hover:bg-[#2b231e] hover:text-[#f2eae4]"
                    }`}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      {item.swatch && (
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-sm border border-white/25"
                          style={{ backgroundColor: item.swatch }}
                        />
                      )}
                      <span className="truncate">{item.label}</span>
                    </span>
                    {hasChildren ? (
                      <span className="text-[10px] text-[#b0a195]">▸</span>
                    ) : (
                      item.shortcut && (
                        <span className="font-mono text-[10px] text-[#7c6d62]">
                          {item.shortcut}
                        </span>
                      )
                    )}
                  </button>
                );
              })}
            </div>

            {activeSubItems && (
              <div
                ref={submenuRef}
                data-testid="dropdown-submenu"
                style={{
                  position: "fixed",
                  top: subCoords.top,
                  left: subCoords.left,
                  maxHeight: subCoords.maxHeight,
                  zIndex: 10000,
                }}
                className="min-w-[195px] overflow-y-auto border border-[#4a3b31] bg-[#201a16] py-1 shadow-2xl"
              >
                {activeSubItems.map((sub, sIdx) => (
                  <button
                    key={sub.id || `${sub.label}-${sIdx}`}
                    type="button"
                    disabled={sub.disabled}
                    onClick={() => {
                      if (sub.disabled) return;
                      setOpen(false);
                      setActiveSubIdx(null);
                      sub.onClick?.();
                    }}
                    className="flex w-full items-center justify-between gap-3 px-2.5 py-1 text-left text-[12px] text-[#f2eae4] transition hover:bg-[#2b231e] hover:text-[#f2eae4] disabled:cursor-not-allowed disabled:text-[#7c6d62]/60"
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      {sub.swatch && (
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-sm border border-white/25"
                          style={{ backgroundColor: sub.swatch }}
                        />
                      )}
                      <span className="truncate font-mono text-[11px]">{sub.label}</span>
                    </span>
                    {sub.shortcut && (
                      <span className="font-mono text-[10px] text-[#7c6d62]">{sub.shortcut}</span>
                    )}
                  </button>
                ))}
              </div>
            )}
          </>,
          document.body
        )}
    </div>
  );
}
