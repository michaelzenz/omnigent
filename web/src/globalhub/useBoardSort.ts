import { useEffect, useState, useSyncExternalStore } from "react";
import type { BoardSort } from "@/hooks/useGlobalHubTasks";
import { globalHubStorageKey } from "@/lib/globalHubStorage";
import { subscribeIdentity } from "@/lib/identity";

const DEFAULT_BOARD_SORT: BoardSort = "updates_first";

function boardSortKey(): string | null {
  return globalHubStorageKey("board-sort");
}

function readBoardSort(key: string | null): BoardSort {
  if (key === null) return DEFAULT_BOARD_SORT;
  try {
    const saved = localStorage.getItem(key);
    return saved === "default" || saved === "updates_first" ? saved : DEFAULT_BOARD_SORT;
  } catch {
    return DEFAULT_BOARD_SORT;
  }
}

function saveBoardSort(key: string | null, sort: BoardSort): void {
  if (key === null) return;
  try {
    if (sort === DEFAULT_BOARD_SORT) localStorage.removeItem(key);
    else localStorage.setItem(key, sort);
  } catch {
    // The sort still holds until the page reloads.
  }
}

/**
 * How the board orders its cards, kept in this browser for the signed-in user.
 * A user who has not picked a sort sees updates first. Until the user is known,
 * a change stays in memory.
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
