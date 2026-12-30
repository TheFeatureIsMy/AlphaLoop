import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { Check, ChevronDown } from "lucide-react";
import { useTheme } from "@/theme/ThemeProvider";
import { cn } from "@/lib/utils";

export interface VoltPopoverOption {
  value: string;
  label: string;
  description?: string;
  badge?: string;
  dotColor?: "bull" | "warn" | "muted" | "accent";
}

/**
 * Custom VOLT / Cyber Obsidian Popover Menu (replaces native OS/iOS <select> pickers).
 * Renders via portal with spring/ease animation, auto above/below placement, and keyboard Escape support.
 */
export function VoltPopoverMenu({
  value,
  options,
  onChange,
  icon,
  ariaLabel,
  align = "left",
  preferAbove = true,
  tone = "default",
  className,
}: {
  value: string;
  options: VoltPopoverOption[];
  onChange: (value: string) => void;
  icon?: ReactNode;
  ariaLabel: string;
  align?: "left" | "right";
  preferAbove?: boolean;
  tone?: "default" | "warn" | "info" | "accent";
  className?: string;
}) {
  const { isCyber } = useTheme();
  const reduce = useReducedMotion();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ left: number; top: number; placeAbove: boolean }>({
    left: 0,
    top: 0,
    placeAbove: preferAbove,
  });
  const btnRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const listId = useId();

  const current = options.find((o) => o.value === value) ?? options[0];

  const computePos = () => {
    const rect = btnRef.current?.getBoundingClientRect();
    if (!rect) return;
    const menuW = 248;
    const estH = Math.min(280, options.length * 52 + 12);
    const spaceAbove = rect.top;
    const spaceBelow = window.innerHeight - rect.bottom;
    const placeAbove = preferAbove ? spaceAbove >= estH || spaceAbove > spaceBelow : spaceBelow < estH && spaceAbove > spaceBelow;
    const rawLeft = align === "right" ? rect.right - menuW : rect.left;
    const left = Math.max(10, Math.min(rawLeft, window.innerWidth - menuW - 10));
    const top = placeAbove ? Math.max(10, rect.top - estH - 6) : rect.bottom + 6;
    setPos({ left, top, placeAbove });
  };

  useEffect(() => {
    if (!open) return;
    computePos();
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!btnRef.current?.contains(t) && !menuRef.current?.contains(t)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    window.addEventListener("resize", computePos);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", computePos);
    };
  }, [open, options.length]);

  const toneCls =
    tone === "warn"
      ? "border-warn/45 bg-warn/10 text-warn"
      : tone === "info"
        ? "border-info/45 bg-info/10 text-info"
        : tone === "accent"
          ? "border-accent/45 bg-accent-soft text-accent-text"
          : "border-border bg-surface text-text-2 hover:border-border-hover hover:text-text";

  const dotCls = (c?: VoltPopoverOption["dotColor"]) =>
    c === "bull"
      ? "bg-bull"
      : c === "warn"
        ? "bg-warn"
        : c === "accent"
          ? "bg-accent"
          : "bg-text-3/60";

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        onClick={() => {
          if (!open) computePos();
          setOpen((v) => !v);
        }}
        className={cn(
          "cyber-control inline-flex cursor-pointer items-center gap-1.5 border px-2 py-1 font-mono text-[10.5px] font-semibold transition-colors",
          isCyber ? "rounded-[2px]" : "rounded-[7px]",
          open && "border-accent/60 text-text",
          toneCls,
          className
        )}
      >
        {icon && <span className="shrink-0 [&>svg]:size-3">{icon}</span>}
        <span className="truncate">{current?.label ?? value}</span>
        <ChevronDown
          className={cn(
            "size-3 shrink-0 opacity-75 transition-transform duration-150",
            open && "rotate-180"
          )}
        />
      </button>

      {typeof document !== "undefined" &&
        createPortal(
          <AnimatePresence>
            {open && (
              <motion.div
                ref={menuRef}
                id={listId}
                role="listbox"
                aria-label={ariaLabel}
                initial={
                  reduce
                    ? { opacity: 0 }
                    : { opacity: 0, y: pos.placeAbove ? 6 : -6, scale: 0.97 }
                }
                animate={reduce ? { opacity: 1 } : { opacity: 1, y: 0, scale: 1 }}
                exit={
                  reduce
                    ? { opacity: 0 }
                    : { opacity: 0, y: pos.placeAbove ? 4 : -4, scale: 0.97 }
                }
                transition={{ duration: 0.14, ease: [0.16, 1, 0.3, 1] }}
                style={{ left: pos.left, top: pos.top, width: 248 }}
                className={cn(
                  "fixed z-[110] overflow-hidden border border-border-hover bg-popover p-1 shadow-modal backdrop-blur-xl",
                  isCyber ? "rounded-[4px]" : "rounded-[10px]"
                )}
              >
                {options.map((opt) => {
                  const active = opt.value === value;
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      role="option"
                      aria-selected={active}
                      onClick={() => {
                        onChange(opt.value);
                        setOpen(false);
                      }}
                      className={cn(
                        "flex w-full cursor-pointer items-start gap-2 px-2.5 py-2 text-left transition-colors",
                        isCyber ? "rounded-[2px]" : "rounded-[7px]",
                        active
                          ? "bg-nav-sel text-on-nav-sel"
                          : "text-text-2 hover:bg-surface hover:text-text"
                      )}
                    >
                      <span className="mt-1 flex shrink-0 items-center">
                        {opt.dotColor ? (
                          <span className={cn("size-1.5 rounded-full", dotCls(opt.dotColor))} />
                        ) : (
                          <span className="size-1.5" />
                        )}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center justify-between gap-1.5">
                          <span className="truncate font-mono text-[11.5px] font-bold">
                            {opt.label}
                          </span>
                          {opt.badge && (
                            <span className="shrink-0 rounded bg-surface px-1.5 py-0.2 font-mono text-[9.5px] text-text-3">
                              {opt.badge}
                            </span>
                          )}
                        </span>
                        {opt.description && (
                          <span className="mt-0.5 block text-[10.5px] leading-snug text-text-3">
                            {opt.description}
                          </span>
                        )}
                      </span>
                      <span className="mt-0.5 shrink-0">
                        {active ? (
                          <Check className="size-3.5 text-accent-text" />
                        ) : (
                          <span className="block size-3.5" />
                        )}
                      </span>
                    </button>
                  );
                })}
              </motion.div>
            )}
          </AnimatePresence>,
          document.body
        )}
    </>
  );
}
