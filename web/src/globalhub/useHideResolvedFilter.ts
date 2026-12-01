import { useEffect, useState, useSyncExternalStore } from "react";
import { globalHubStorageKey } from "@/lib/globalHubStorage";
import { subscribeIdentity } from "@/lib/identity";

function hideResolvedKey(): string | null {
  return globalHubStorageKey("hide-resolved");
}

function readHideResolved(key: string | null): boolean {
  if (key === null) return false;
  try {
    return localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function saveHideResolved(key: string | null, hideResolved: boolean): void {
  if (key === null) return;
  try {
    if (hideResolved) localStorage.setItem(key, "1");
    else localStorage.removeItem(key);
  } catch {
    // The toggle still holds until the page reloads.
  }
}

/**
 * Whether the board hides its agent-resolved tasks, kept in this browser for
 * the signed-in user. It applies to a search too. Until the user is known, a
 * change stays in memory.
 *
 * @returns The toggle, and a function that sets it.
 */
export function useHideResolvedFilter(): [boolean, (hideResolved: boolean) => void] {
  const key = useSyncExternalStore(subscribeIdentity, hideResolvedKey, () => null);
  const [hideResolved, setHideResolved] = useState(() => readHideResolved(key));
  const [loadedKey, setLoadedKey] = useState(key);
  if (loadedKey !== key) {
    setLoadedKey(key);
    setHideResolved(readHideResolved(key));
  }
  useEffect(() => saveHideResolved(key, hideResolved), [key, hideResolved]);
  return [hideResolved, setHideResolved];
}
