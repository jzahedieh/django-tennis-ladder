import { type QueryKey, focusManager, hashKey } from "@tanstack/react-query";

export const QUERY_STALE_TIME_MS = 30_000;
export const APP_FOCUS_REFETCH_MIN_AGE_MS = 5_000;
export const AUTO_REFRESH_INTERVAL_MS = 5 * 60 * 1000;
export const COMPETITIONS_LIST_QUERY_KEY = ["competitions-list"] as const;

export interface AppStateLike {
  currentState?: string | null;
  addEventListener: (
    type: "change",
    listener: (nextAppState: string) => void
  ) => { remove: () => void };
}

export interface FocusManagerLike {
  setFocused: (focused?: boolean) => void;
  setEventListener: (
    setup: (setFocused: (focused?: boolean) => void) => (() => void) | undefined
  ) => void;
}

export interface QueryFocusSnapshot {
  state: {
    dataUpdatedAt: number;
    isInvalidated: boolean;
    status: string;
  };
}

export interface QueryScreenFocusSnapshot extends QueryFocusSnapshot {
  state: QueryFocusSnapshot["state"] & {
    fetchStatus: string;
  };
}

export function isAppStateActive(state: string | null | undefined): boolean {
  return state === "active";
}

export function configureNativeFocusManager(
  appState: AppStateLike,
  targetFocusManager: FocusManagerLike = focusManager
): void {
  if (appState.currentState) {
    targetFocusManager.setFocused(isAppStateActive(appState.currentState));
  }

  targetFocusManager.setEventListener((handleFocus) => {
    const subscription = appState.addEventListener("change", (nextState) => {
      handleFocus(isAppStateActive(nextState));
    });
    return () => {
      subscription.remove();
    };
  });
}

export function shouldRefetchOnAppFocus(
  query: QueryFocusSnapshot,
  isScreenFocused: boolean,
  now = Date.now(),
  minAgeMs = APP_FOCUS_REFETCH_MIN_AGE_MS
): "always" | false {
  if (!isScreenFocused) {
    return false;
  }
  if (query.state.isInvalidated || query.state.status === "error") {
    return "always";
  }
  return now - query.state.dataUpdatedAt >= minAgeMs ? "always" : false;
}

export function getScreenAutoRefreshInterval(
  isScreenFocused: boolean,
  enabled = true,
  intervalMs = AUTO_REFRESH_INTERVAL_MS
): number | false {
  return isScreenFocused && enabled ? intervalMs : false;
}

export function shouldRefetchOnScreenFocus(
  query: QueryScreenFocusSnapshot | undefined,
  staleTimeMs = QUERY_STALE_TIME_MS,
  now = Date.now()
): boolean {
  if (!query || query.state.fetchStatus === "fetching") {
    return false;
  }
  if (query.state.isInvalidated || query.state.status === "error") {
    return true;
  }
  return now - query.state.dataUpdatedAt >= staleTimeMs;
}

export interface FocusedQueryRegistry {
  register: (queryKey: QueryKey) => () => void;
  getKeys: () => QueryKey[];
  hasKeys: () => boolean;
  subscribe: (listener: () => void) => () => void;
}

export function createFocusedQueryRegistry(): FocusedQueryRegistry {
  const entries = new Map<string, { queryKey: QueryKey; count: number }>();
  const listeners = new Set<() => void>();

  const notify = () => {
    listeners.forEach((listener) => {
      listener();
    });
  };

  return {
    register(queryKey: QueryKey) {
      const keyHash = hashKey(queryKey);
      const wasEmpty = entries.size === 0;
      const existing = entries.get(keyHash);
      if (existing) {
        existing.count += 1;
      } else {
        entries.set(keyHash, { queryKey, count: 1 });
      }
      if (wasEmpty && entries.size > 0) {
        notify();
      }

      let removed = false;
      return () => {
        if (removed) {
          return;
        }
        removed = true;
        const current = entries.get(keyHash);
        if (!current) {
          return;
        }
        if (current.count <= 1) {
          entries.delete(keyHash);
          if (entries.size === 0) {
            notify();
          }
        } else {
          current.count -= 1;
        }
      };
    },
    getKeys() {
      return Array.from(entries.values(), (entry) => entry.queryKey);
    },
    hasKeys() {
      return entries.size > 0;
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}

export const focusedQueryRegistry = createFocusedQueryRegistry();

export interface RefetchableQueryClientLike {
  refetchQueries: (
    filters: { queryKey: QueryKey; exact?: boolean; type?: "active" },
    options?: { cancelRefetch?: boolean }
  ) => Promise<void>;
}

export async function refetchFocusedQueries(
  queryClient: RefetchableQueryClientLike,
  registry: FocusedQueryRegistry = focusedQueryRegistry,
  extraQueryKeys: readonly QueryKey[] = [COMPETITIONS_LIST_QUERY_KEY]
): Promise<void> {
  const seen = new Set<string>();
  const tasks: Promise<void>[] = [];

  for (const key of registry.getKeys()) {
    const keyHash = hashKey(key);
    if (seen.has(keyHash)) {
      continue;
    }
    seen.add(keyHash);
    tasks.push(
      queryClient.refetchQueries(
        { queryKey: key, exact: true, type: "active" },
        { cancelRefetch: false }
      )
    );
  }

  for (const key of extraQueryKeys) {
    tasks.push(
      queryClient.refetchQueries(
        { queryKey: key, exact: false, type: "active" },
        { cancelRefetch: false }
      )
    );
  }

  await Promise.allSettled(tasks);
}
