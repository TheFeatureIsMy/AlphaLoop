import { useEffect, useRef, type RefObject } from "react";

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

// Open dialogs in mount order; only the last one owns Escape and Tab, so a modal opened on top
// of a drawer closes alone instead of taking the layer underneath with it.
const openDialogs: object[] = [];

// Children that autoFocus (cmdk inputs, first form fields) grab focus during commit, before the
// effect below can read document.activeElement, so the trigger is recorded at interaction time.
let lastInteractionFocus: HTMLElement | null = null;
let trackingInstalled = false;

function trackInteractionFocus() {
  if (trackingInstalled || typeof document === "undefined") return;
  trackingInstalled = true;
  const record = () => {
    const el = document.activeElement as HTMLElement | null;
    if (el && el !== document.body) lastInteractionFocus = el;
  };
  document.addEventListener("click", record, true);
  document.addEventListener("keydown", record, true);
}

/**
 * Shared accessible dialog keyboard behavior:
 * - Closes on Escape (captured cleanly even inside nested widgets like cmdk)
 * - Traps Tab focus inside container
 * - Restores focus to the previous trigger element when closed
 * - Yields to a dialog stacked on top of it
 */
export function useDialogFocus(
  open: boolean,
  containerRef: RefObject<HTMLElement | null>,
  onClose: () => void
) {
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  // Must run at mount: the click that opens a dialog happens before the open effect below.
  useEffect(() => {
    trackInteractionFocus();
  }, []);

  useEffect(() => {
    if (!open) return;
    const root = containerRef.current;
    let prev = document.activeElement as HTMLElement | null;
    if (!prev || prev === document.body || root?.contains(prev)) {
      const candidate = lastInteractionFocus;
      prev =
        candidate && candidate !== document.body && candidate.isConnected && !root?.contains(candidate)
          ? candidate
          : null;
    }
    const token = {};
    openDialogs.push(token);

    const raf = requestAnimationFrame(() => {
      const root = containerRef.current;
      if (!root || root.contains(document.activeElement)) return;
      const first = root.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      (first ?? root).focus({ preventScroll: true });
    });

    const onKeyDown = (e: KeyboardEvent) => {
      if (openDialogs[openDialogs.length - 1] !== token) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (e.key !== "Tab") return;
      const root = containerRef.current;
      if (!root) return;
      const nodes = Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
        (el) => el.offsetParent !== null || el === document.activeElement
      );
      if (nodes.length === 0) {
        e.preventDefault();
        root.focus({ preventScroll: true });
        return;
      }
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      if (e.shiftKey) {
        if (document.activeElement === first || !root.contains(document.activeElement)) {
          e.preventDefault();
          last.focus();
        }
      } else if (document.activeElement === last || !root.contains(document.activeElement)) {
        e.preventDefault();
        first.focus();
      }
    };

    window.addEventListener("keydown", onKeyDown, true);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("keydown", onKeyDown, true);
      const idx = openDialogs.indexOf(token);
      if (idx >= 0) openDialogs.splice(idx, 1);
      if (prev?.isConnected) prev.focus({ preventScroll: true });
    };
  }, [open, containerRef]);
}
