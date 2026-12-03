"use client";
import { usePathname, useSearchParams } from "next/navigation";
import { useState } from "react";

/** A filter kept in the address bar too, so coming back to the page (← or browser back) shows the same view.
 *  Local state keeps typing smooth; the URL is only a copy, read once when the page opens. */
export function useUrlState<T extends string = string>(key: string, fallback = "" as T): [T, (v: T) => void] {
  const params = useSearchParams();
  const [value, setValue] = useState<T>(() => (params.get(key) as T | null) ?? fallback);
  const set = (v: T) => {
    setValue(v);
    const url = new URL(window.location.href);
    if (v === fallback) url.searchParams.delete(key); else url.searchParams.set(key, v);
    // replaceState, not router.replace: no history entry per keystroke, and Next keeps useSearchParams in step
    window.history.replaceState(null, "", url);
  };
  return [value, set];
}

/** `from=<this page's address>`, for links into an article, so its ← comes back to this exact view. */
export function useHere() {
  const path = usePathname();
  const qs = useSearchParams().toString();
  return `from=${encodeURIComponent(qs ? `${path}?${qs}` : path)}`;
}

/** The page an article was opened from, only if it is inside this bot (a crafted link can't send people elsewhere). */
export function useFrom(bot: string) {
  const from = useSearchParams().get("from");
  return from?.startsWith(`/${bot}/`) ? from : null;
}
