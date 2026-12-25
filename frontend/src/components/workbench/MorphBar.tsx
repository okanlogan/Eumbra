import { forwardRef, useImperativeHandle, useRef } from "react";
import { Pause, Play, X } from "lucide-react";

export interface MorphBarHandle {
  /** Written directly to the DOM so playback never re-renders the Workbench. */
  setProgress: (t: number) => void;
}

interface MorphBarProps {
  first: string;
  second: string;
  playing: boolean;
  onPlayingChange: (playing: boolean) => void;
  onSeek: (t: number) => void;
  onClose: () => void;
}

const button =
  "inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-[var(--radius-md)] text-ink-2 hover:bg-raised hover:text-ink";

const MorphBar = forwardRef<MorphBarHandle, MorphBarProps>(function MorphBar(
  { first, second, playing, onPlayingChange, onSeek, onClose }, ref
) {
  const slider = useRef<HTMLInputElement>(null);
  useImperativeHandle(ref, () => ({
    setProgress(t) {
      if (slider.current) slider.current.value = String(t);
    },
  }), []);
  return (
    <div
      role="group"
      aria-label="Morph playback"
      data-testid="morph-bar"
      className="absolute bottom-3 left-1/2 z-20 flex w-[min(420px,calc(100%-24px))] -translate-x-1/2 items-center gap-2 rounded-[var(--radius-md)] border border-hairline bg-panel px-2 py-1.5 text-[11px] text-ink-2 shadow-[var(--shadow-float)]"
    >
      <button type="button" className={button} aria-label={playing ? "Pause morph" : "Play morph"}
        onClick={() => onPlayingChange(!playing)}>
        {playing ? <Pause size={14} /> : <Play size={14} />}
      </button>
      <span className="max-w-[90px] truncate" title={first}>{first}</span>
      <input ref={slider} type="range" min={0} max={1} step={0.001} defaultValue={0}
        aria-label="Morph position" className="min-w-0 flex-1"
        onChange={(e) => onSeek(Number(e.currentTarget.value))} />
      <span className="max-w-[90px] truncate" title={second}>{second}</span>
      <button type="button" className={button} aria-label="Close morph" onClick={onClose}>
        <X size={14} />
      </button>
    </div>
  );
});

export default MorphBar;
