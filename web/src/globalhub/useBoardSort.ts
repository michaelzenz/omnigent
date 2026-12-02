import { useEffect, useState, useSyncExternalStore } from "react";
import type { BoardSort } from "@/hooks/useGlobalHubTasks";
import { globalHubStorageKey } from "@/lib/globalHubStorage";
import { subscribeIdentity } from "@/lib/identity";

function boardSortKey(): string | null {
  return globalHubStorageKey("board-sort");
}

function readBoardSort(key: string | null): BoardSort {
  if (key === null) return "default";
  try {
    return localStorage.getItem(key) === "updates_first" ? "updates_first" : "default";
  } catch {
    return "default";
  }
}

function saveBoardSort(key: string | null, sort: BoardSort): void {
  if (key === null) return;
  try {
    if (sort === "default") localStorage.removeItem(key);
    else localStorage.setItem(key, sort);
  } catch {
    // The sort still holds until the page reloads.
  }
}

/**
 * How the board orders its cards, kept in this browser for the signed-in user.
 * Until the user is known, a change stays in memory.
 *
 * @returns The sort, and a function that sets it.
 */
export function useBoardSort(): [BoardSort, (sort: BoardSort) => void] {
  const key = useSyncExternalStore(subscribeIdentity, boardSortKey, () => null);
  const [sort, setSort] = useState(() => readBoardSort(key));
  const [loadedKey, setLoadedKey] = useState(key);
  if (loadedKey !== key) {
    setLoadedKey(key);
    setSort(readBoardSort(key));
  }
  useEffect(() => saveBoardSort(key, sort), [key, sort]);
  return [sort, setSort];
}
