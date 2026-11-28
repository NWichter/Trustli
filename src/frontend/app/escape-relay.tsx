"use client";

import { useEffect } from "react";

const OVERLAY = '[role="dialog"], [aria-modal="true"], [role="menu"], [role="listbox"], .drawer-scrim';

export default function EscapeRelay() {
  useEffect(() => {
    if (window.top === window) return;
    const open = () => document.querySelector(OVERLAY) !== null;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const before = open();
      setTimeout(() => {
        if (before && !open()) return;
        window.top?.postMessage({ type: "trustroom:escape" }, "*");
      }, 60);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);
  return null;
}
