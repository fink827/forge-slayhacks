import type { KeyboardEvent } from "react";

/** Arrow keys, Home and End for a row of tabs (one tab stop; the panel follows the focus). */
export function tabKeys(e: KeyboardEvent<HTMLElement>) {
  const tabs = [...e.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]')];
  const i = tabs.indexOf(document.activeElement as HTMLElement);
  const to = e.key === "ArrowRight" ? (i + 1) % tabs.length : e.key === "ArrowLeft" ? (i - 1 + tabs.length) % tabs.length
    : e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : -1;
  if (i < 0 || to < 0 || e.metaKey || e.ctrlKey || e.altKey) return;
  e.preventDefault();
  tabs[to].focus();
  tabs[to].click();
}

/** What ties one tab to the design panel. */
export const tabProps = (id: string, on: boolean) =>
  ({ role: "tab", id: `design-tab-${id}`, "aria-selected": on, "aria-controls": on ? "design-panel" : undefined, tabIndex: on ? 0 : -1 }) as const;
export const panelProps = (id: string) => ({ role: "tabpanel", id: "design-panel", "aria-labelledby": `design-tab-${id}` }) as const;
