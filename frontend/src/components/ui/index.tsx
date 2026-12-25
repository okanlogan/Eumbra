/**
 * Studio UI primitives. Purely presentational: no state beyond what callers pass in, no effects.
 * Every component forwards `data-testid` (as `testId`) to the element that carries the role, so
 * existing test hooks keep their exact element.
 */
import { memo, type ButtonHTMLAttributes, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";

export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}

/* ------------------------------------------------------------------ Button */

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "xs" | "sm" | "md";

const BTN_BASE =
  "inline-flex shrink-0 items-center justify-center gap-1.5 whitespace-nowrap font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-45";
const BTN_SIZE: Record<ButtonSize, string> = {
  xs: "h-6 rounded-[var(--radius-sm)] px-2 text-[11px]",
  sm: "h-7 rounded-[var(--radius-sm)] px-2.5 text-xs",
  md: "h-8 rounded-[var(--radius-md)] px-3 text-[13px]",
};
const BTN_VARIANT: Record<ButtonVariant, string> = {
  primary: "bg-copper text-canvas hover:bg-copper-hi active:bg-copper-md shadow-[var(--shadow-raised)]",
  secondary:
    "bg-raised text-ink-2 ring-1 ring-inset ring-hairline hover:bg-lift hover:text-ink shadow-[var(--shadow-raised)]",
  ghost: "text-ink-2 hover:bg-raised hover:text-ink",
  danger: "bg-danger-wash text-danger ring-1 ring-inset ring-danger-line/60 hover:bg-danger-fill hover:text-ink",
};

export function buttonClass(variant: ButtonVariant = "secondary", size: ButtonSize = "sm", extra?: string): string {
  return cx(BTN_BASE, BTN_SIZE[size], BTN_VARIANT[variant], extra);
}

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  testId?: string;
}

export function Button({ variant = "secondary", size = "sm", testId, className, type = "button", ...rest }: ButtonProps) {
  return <button type={type} data-testid={testId} className={buttonClass(variant, size, className)} {...rest} />;
}

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  active?: boolean;
  size?: "sm" | "md";
  testId?: string;
}

/** Square icon-only button. `label` becomes the tooltip and accessible name. */
export function IconButton({ label, active, size = "sm", testId, className, type = "button", children, ...rest }: IconButtonProps) {
  return (
    <button
      type={type}
      aria-label={label}
      title={label}
      data-testid={testId}
      aria-pressed={active === undefined ? undefined : active}
      className={cx(
        "inline-flex shrink-0 items-center justify-center rounded-[var(--radius-sm)] transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        size === "sm" ? "h-7 w-7" : "h-8 w-8",
        active ? "studio-active bg-copper-wash text-copper-hi ring-1 ring-inset ring-copper-glow" : "text-ink-2 hover:bg-raised hover:text-ink",
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}

/* --------------------------------------------------------------- Segmented */

export interface SegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  title?: string;
  testId?: string;
  icon?: ReactNode;
  disabled?: boolean;
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  size = "sm",
  testId,
  ariaLabel,
  className,
  disabled,
}: {
  value: T | null;
  options: ReadonlyArray<SegmentedOption<T>>;
  onChange?: (v: T) => void;
  size?: "xs" | "sm";
  testId?: string;
  ariaLabel?: string;
  className?: string;
  disabled?: boolean;
}) {
  return (
    <div
      role="group"
      aria-label={ariaLabel}
      data-testid={testId}
      className={cx(
        "inline-flex shrink-0 items-center gap-0.5 rounded-[var(--radius-md)] bg-well p-0.5 ring-1 ring-inset ring-hairline",
        disabled && "opacity-45",
        className,
      )}
    >
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            title={o.title}
            data-testid={o.testId}
            aria-pressed={active}
            disabled={disabled || o.disabled}
            onClick={() => onChange?.(o.value)}
            className={cx(
              "inline-flex items-center gap-1 whitespace-nowrap rounded-[var(--radius-sm)] font-medium transition-colors disabled:cursor-not-allowed",
              size === "xs" ? "h-5 px-1.5 text-[10px]" : "h-6 px-2 text-[11px]",
              active ? "studio-active bg-raised text-copper-hi shadow-[var(--shadow-raised)] ring-1 ring-inset ring-hairline" : "text-ink-3 hover:text-ink",
            )}
          >
            {o.icon}
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

/* -------------------------------------------------------------------- Tabs */

export interface TabItem<T extends string> {
  value: T;
  label: ReactNode;
  icon?: ReactNode;
  testId?: string;
  badge?: ReactNode;
}

/** Underline tabs. Buttons keep `aria-pressed` so existing selectors stay valid. */
export function Tabs<T extends string>({
  value,
  items,
  onChange,
  ariaLabel,
  className,
  trailing,
}: {
  value: T;
  items: ReadonlyArray<TabItem<T>>;
  onChange: (v: T) => void;
  ariaLabel?: string;
  className?: string;
  trailing?: ReactNode;
}) {
  return (
    <div role="group" aria-label={ariaLabel} className={cx("flex shrink-0 items-stretch gap-1 border-b border-hairline px-2", className)}>
      {items.map((it) => {
        const active = it.value === value;
        return (
          <button
            key={it.value}
            type="button"
            data-testid={it.testId}
            aria-pressed={active}
            onClick={() => onChange(it.value)}
            className={cx(
              "relative -mb-px inline-flex items-center gap-1.5 px-2 py-2 text-[11px] font-semibold tracking-wide transition-colors",
              active ? "text-ink" : "text-ink-3 hover:text-ink-2",
            )}
          >
            {it.icon}
            {it.label}
            {it.badge}
            <span
              aria-hidden
              className={cx(
                "absolute inset-x-1 bottom-0 h-[2px] rounded-full transition-colors",
                active ? "bg-copper" : "bg-transparent",
              )}
            />
          </button>
        );
      })}
      {trailing && <div className="ml-auto flex items-center gap-1">{trailing}</div>}
    </div>
  );
}

/* ----------------------------------------------------------------- Surface */

export type SurfaceLevel = "well" | "panel" | "raised";
const SURFACE: Record<SurfaceLevel, string> = {
  well: "bg-well shadow-[var(--shadow-inset)]",
  panel: "bg-panel ring-1 ring-inset ring-hairline",
  raised: "bg-raised ring-1 ring-inset ring-hairline shadow-[var(--shadow-raised)]",
};

export function surfaceClass(level: SurfaceLevel = "panel", extra?: string): string {
  return cx("rounded-[var(--radius-lg)]", SURFACE[level], extra);
}

export function Surface({
  level = "panel",
  className,
  children,
  testId,
  as: Tag = "section",
}: {
  level?: SurfaceLevel;
  className?: string;
  children?: ReactNode;
  testId?: string;
  as?: "section" | "div" | "aside";
}) {
  return (
    <Tag data-testid={testId} className={surfaceClass(level, className)}>
      {children}
    </Tag>
  );
}

/* ----------------------------------------------------------- SectionHeader */

/** Small uppercase eyebrow header. Collapsible when `open`/`onToggle` are given. */
export function SectionHeader({
  title,
  icon,
  actions,
  open,
  onToggle,
  className,
  testId,
}: {
  title: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  open?: boolean;
  onToggle?: () => void;
  className?: string;
  testId?: string;
}) {
  const label = (
    <span className="flex min-w-0 items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-3">
      {onToggle && (
        <ChevronDown
          aria-hidden
          className={cx("h-3 w-3 shrink-0 transition-transform", open ? "" : "-rotate-90")}
        />
      )}
      {icon}
      <span className="truncate">{title}</span>
    </span>
  );
  return (
    <div data-testid={testId} className={cx("flex min-h-7 items-center gap-2", className)}>
      {onToggle ? (
        <button type="button" aria-expanded={open} onClick={onToggle} className="flex min-w-0 flex-1 items-center hover:[&>span]:text-ink-2">
          {label}
        </button>
      ) : (
        <div className="min-w-0 flex-1">{label}</div>
      )}
      {actions && <div className="flex shrink-0 items-center gap-1">{actions}</div>}
    </div>
  );
}

/* ------------------------------------------------------------------- Badge */

export type BadgeTone = "ok" | "warn" | "danger" | "info" | "neutral" | "copper";
const BADGE: Record<BadgeTone, string> = {
  ok: "bg-ok/10 text-ok ring-ok/25",
  warn: "bg-warn/10 text-warn ring-warn/25",
  danger: "bg-danger/10 text-danger ring-danger/30",
  info: "bg-info/10 text-info ring-info/25",
  neutral: "bg-raised text-ink-3 ring-hairline",
  copper: "bg-copper-wash text-copper-hi ring-copper-glow",
};

export function badgeClass(tone: BadgeTone = "neutral", extra?: string): string {
  return cx(
    "inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-1.5 py-px text-[10px] font-semibold ring-1 ring-inset",
    BADGE[tone],
    extra,
  );
}

export function Badge({
  tone = "neutral",
  dot,
  children,
  className,
  title,
  testId,
}: {
  tone?: BadgeTone;
  dot?: boolean;
  children?: ReactNode;
  className?: string;
  title?: string;
  testId?: string;
}) {
  return (
    <span data-testid={testId} title={title} className={badgeClass(tone, className)}>
      {dot && <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

/* ---------------------------------------------------------------------- Kbd */

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="rounded-[var(--radius-xs)] bg-well px-1 font-mono text-[10px] text-ink-3 ring-1 ring-inset ring-hairline">
      {children}
    </kbd>
  );
}

/* ------------------------------------------------------------- DrawerHeader */

/** 28px studio drawer header: icon + title on the left, inline actions on the right. */
export const DrawerHeader = memo(function DrawerHeader({
  icon,
  title,
  meta,
  actions,
  className,
  testId,
}: {
  icon?: ReactNode;
  title: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  className?: string;
  testId?: string;
}) {
  return (
    <div
      data-testid={testId}
      className={cx("flex h-7 shrink-0 items-center gap-2 border-b border-hairline bg-panel px-2.5", className)}
    >
      {icon && <span className="flex shrink-0 text-copper [&>svg]:h-3.5 [&>svg]:w-3.5">{icon}</span>}
      <span className="shrink-0 text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-2">{title}</span>
      {meta && <span className="min-w-0 truncate text-[10px] text-ink-3">{meta}</span>}
      {actions && <div className="ml-auto flex shrink-0 items-center gap-0.5">{actions}</div>}
    </div>
  );
});

/* -------------------------------------------------------------- ToolbarGroup */

/** Groups command-bar controls; hairline divider on the left between groups. */
export function ToolbarGroup({
  children,
  className,
  divider = true,
  label,
}: {
  children: ReactNode;
  className?: string;
  divider?: boolean;
  label?: string;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cx(
        "flex shrink-0 items-center gap-1",
        divider && "border-l border-hairline pl-2 ml-1",
        className,
      )}
    >
      {children}
    </div>
  );
}

/** Page header shared by Benchmark, Converter and Tool Manager. */
export function PageHeader({
  icon,
  title,
  subtitle,
  actions,
  status,
}: {
  icon?: ReactNode;
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  status?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-center gap-x-4 gap-y-2">
      {icon && (
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-md)] bg-copper-wash text-copper-hi ring-1 ring-inset ring-copper-glow [&>svg]:h-[18px] [&>svg]:w-[18px]">
          {icon}
        </span>
      )}
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-[17px] font-semibold tracking-tight text-ink">{title}</h1>
          {status}
        </div>
        {subtitle && <p className="mt-0.5 text-xs text-ink-3">{subtitle}</p>}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

/** KPI tile: eyebrow label, tabular readout value, optional sub line. */
export function StatTile({
  label,
  value,
  sub,
  accent,
  testId,
  title,
}: {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  accent?: string;
  testId?: string;
  title?: string;
}) {
  return (
    <div data-testid={testId} title={title} className={surfaceClass("raised", "relative min-w-0 overflow-hidden px-3 py-2.5")}>
      {accent && <span aria-hidden className={cx("absolute inset-y-2 left-0 w-[2px] rounded-full", accent)} />}
      <div className="truncate text-[10px] font-semibold uppercase tracking-[0.08em] text-ink-3">{label}</div>
      <div className="mt-1 truncate text-lg font-medium leading-tight text-ink">{value}</div>
      {sub && <div className="mt-0.5 truncate text-[11px] text-ink-3">{sub}</div>}
    </div>
  );
}
