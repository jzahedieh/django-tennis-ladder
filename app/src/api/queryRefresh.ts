import { focusManager } from "@tanstack/react-query";

export const QUERY_STALE_TIME_MS = 30_000;
export const APP_FOCUS_REFETCH_MIN_AGE_MS = 5_000;
export const AUTO_REFRESH_INTERVAL_MS = 5 * 60 * 1000;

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
