import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { setTimeout as delay } from "node:timers/promises";

import {
  QueryClient,
  QueryObserver,
  environmentManager,
  focusManager,
} from "@tanstack/react-query";

import {
  APP_FOCUS_REFETCH_MIN_AGE_MS,
  AUTO_REFRESH_INTERVAL_MS,
  QUERY_STALE_TIME_MS,
  type AppStateLike,
  configureNativeFocusManager,
  getScreenAutoRefreshInterval,
  isAppStateActive,
  shouldRefetchOnAppFocus,
  shouldRefetchOnScreenFocus,
} from "../queryRefresh.ts";

function createFakeAppState(initialState: string | null = "active") {
  let listener: ((nextState: string) => void) | null = null;
  let removedCount = 0;

  const appState: AppStateLike = {
    currentState: initialState,
    addEventListener(type, cb) {
      assert.equal(type, "change");
      listener = cb;
      return {
        remove() {
          removedCount += 1;
          if (listener === cb) {
            listener = null;
          }
        },
      };
    },
  };

  return {
    appState,
    emit(nextState: string) {
      appState.currentState = nextState;
      listener?.(nextState);
    },
    get removedCount() {
      return removedCount;
    },
    get hasListener() {
      return listener !== null;
    },
  };
}

function resetFocusManager() {
  focusManager.setFocused(undefined);
  focusManager.setEventListener(() => undefined);
}

describe("queryRefresh policy helpers", () => {
  it("treats only 'active' AppState as active", () => {
    assert.equal(isAppStateActive("active"), true);
    assert.equal(isAppStateActive("background"), false);
    assert.equal(isAppStateActive("inactive"), false);
    assert.equal(isAppStateActive("unknown"), false);
    assert.equal(isAppStateActive(null), false);
    assert.equal(isAppStateActive(undefined), false);
  });

  it("evaluates shouldRefetchOnAppFocus based on screen focus, age, invalidation, and error status", () => {
    const now = 100_000;

    // Unfocused screens never refetch on app focus, even when stale/invalidated/errored.
    assert.equal(
      shouldRefetchOnAppFocus(
        { state: { dataUpdatedAt: 0, isInvalidated: false, status: "success" } },
        false,
        now
      ),
      false
    );
    assert.equal(
      shouldRefetchOnAppFocus(
        { state: { dataUpdatedAt: now, isInvalidated: true, status: "success" } },
        false,
        now
      ),
      false
    );
    assert.equal(
      shouldRefetchOnAppFocus(
        { state: { dataUpdatedAt: now, isInvalidated: false, status: "error" } },
        false,
        now
      ),
      false
    );

    // Focused screen debounces very fresh successful data.
    assert.equal(
      shouldRefetchOnAppFocus(
        {
          state: {
            dataUpdatedAt: now - (APP_FOCUS_REFETCH_MIN_AGE_MS - 1),
            isInvalidated: false,
            status: "success",
          },
        },
        true,
        now
      ),
      false
    );

    // Focused screen refetches at/past minAgeMs, when invalidated, or when errored.
    assert.equal(
      shouldRefetchOnAppFocus(
        {
          state: {
            dataUpdatedAt: now - APP_FOCUS_REFETCH_MIN_AGE_MS,
            isInvalidated: false,
            status: "success",
          },
        },
        true,
        now
      ),
      "always"
    );
    assert.equal(
      shouldRefetchOnAppFocus(
        { state: { dataUpdatedAt: now, isInvalidated: true, status: "success" } },
        true,
        now
      ),
      "always"
    );
    assert.equal(
      shouldRefetchOnAppFocus(
        { state: { dataUpdatedAt: now, isInvalidated: false, status: "error" } },
        true,
        now
      ),
      "always"
    );
  });

  it("enables 5-minute auto-refresh only when screen is focused and query is enabled", () => {
    assert.equal(AUTO_REFRESH_INTERVAL_MS, 5 * 60 * 1000);
    assert.equal(getScreenAutoRefreshInterval(true, true), AUTO_REFRESH_INTERVAL_MS);
    assert.equal(getScreenAutoRefreshInterval(false, true), false);
    assert.equal(getScreenAutoRefreshInterval(true, false), false);
    assert.equal(getScreenAutoRefreshInterval(false, false), false);
    assert.equal(getScreenAutoRefreshInterval(true, true, 1_234), 1_234);
  });

  it("evaluates shouldRefetchOnScreenFocus safely for missing, fetching, fresh, stale, invalidated, and error states", () => {
    const now = 200_000;

    assert.equal(shouldRefetchOnScreenFocus(undefined, QUERY_STALE_TIME_MS, now), false);
    assert.equal(
      shouldRefetchOnScreenFocus(
        {
          state: {
            dataUpdatedAt: 0,
            isInvalidated: true,
            status: "error",
            fetchStatus: "fetching",
          },
        },
        QUERY_STALE_TIME_MS,
        now
      ),
      false
    );
    assert.equal(
      shouldRefetchOnScreenFocus(
        {
          state: {
            dataUpdatedAt: now - (QUERY_STALE_TIME_MS - 1),
            isInvalidated: false,
            status: "success",
            fetchStatus: "idle",
          },
        },
        QUERY_STALE_TIME_MS,
        now
      ),
      false
    );
    assert.equal(
      shouldRefetchOnScreenFocus(
        {
          state: {
            dataUpdatedAt: now - QUERY_STALE_TIME_MS,
            isInvalidated: false,
            status: "success",
            fetchStatus: "idle",
          },
        },
        QUERY_STALE_TIME_MS,
        now
      ),
      true
    );
    assert.equal(
      shouldRefetchOnScreenFocus(
        {
          state: {
            dataUpdatedAt: now,
            isInvalidated: true,
            status: "success",
            fetchStatus: "idle",
          },
        },
        QUERY_STALE_TIME_MS,
        now
      ),
      true
    );
    assert.equal(
      shouldRefetchOnScreenFocus(
        {
          state: {
            dataUpdatedAt: now,
            isInvalidated: false,
            status: "error",
            fetchStatus: "idle",
          },
        },
        QUERY_STALE_TIME_MS,
        now
      ),
      true
    );
  });
});

describe("configureNativeFocusManager integration", () => {
  it("syncs initial AppState including background", () => {
    const fake = createFakeAppState("background");
    try {
      configureNativeFocusManager(fake.appState, focusManager);
      assert.equal(focusManager.isFocused(), false);

      const fakeActive = createFakeAppState("active");
      configureNativeFocusManager(fakeActive.appState, focusManager);
      assert.equal(focusManager.isFocused(), true);
    } finally {
      resetFocusManager();
    }
  });

  it("refetches only the focused screen observer on app resume and cleans up AppState listener on unmount", async () => {
    const fake = createFakeAppState("active");
    const queryClient = new QueryClient({
      defaultOptions: { queries: { staleTime: QUERY_STALE_TIME_MS, retry: false } },
    });

    let focusedCalls = 0;
    let blurredCalls = 0;
    let focusedObserver: QueryObserver<number> | undefined;
    let blurredObserver: QueryObserver<number> | undefined;
    let unsubFocused: (() => void) | undefined;
    let unsubBlurred: (() => void) | undefined;

    try {
      configureNativeFocusManager(fake.appState, focusManager);
      queryClient.mount();
      assert.equal(fake.hasListener, true);

      focusedObserver = new QueryObserver(queryClient, {
        queryKey: ["screen-focused"],
        queryFn: async () => ++focusedCalls,
        refetchOnWindowFocus: (query) =>
          shouldRefetchOnAppFocus(query, true, Date.now(), 15),
      });
      blurredObserver = new QueryObserver(queryClient, {
        queryKey: ["screen-blurred"],
        queryFn: async () => ++blurredCalls,
        refetchOnWindowFocus: (query) =>
          shouldRefetchOnAppFocus(query, false, Date.now(), 15),
      });

      unsubFocused = focusedObserver.subscribe(() => {});
      unsubBlurred = blurredObserver.subscribe(() => {});

      await delay(25);
      assert.equal(focusedCalls, 1);
      assert.equal(blurredCalls, 1);

      fake.emit("background");
      assert.equal(focusManager.isFocused(), false);

      // Stay in background longer than the test minAgeMs (15ms).
      await delay(30);

      fake.emit("active");
      assert.equal(focusManager.isFocused(), true);

      await delay(30);
      assert.equal(focusedCalls, 2);
      assert.equal(blurredCalls, 1);

      unsubFocused();
      unsubFocused = undefined;
      unsubBlurred();
      unsubBlurred = undefined;
      focusedObserver.destroy();
      focusedObserver = undefined;
      blurredObserver.destroy();
      blurredObserver = undefined;

      queryClient.unmount();
      assert.equal(fake.removedCount, 1);
      assert.equal(fake.hasListener, false);
    } finally {
      unsubFocused?.();
      unsubBlurred?.();
      focusedObserver?.destroy();
      blurredObserver?.destroy();
      queryClient.unmount();
      queryClient.clear();
      resetFocusManager();
    }
  });

  it("polls while active & focused, pauses in background, and stops when blurred", async () => {
    const fake = createFakeAppState("active");
    const prevIsServer = environmentManager.isServer();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { staleTime: QUERY_STALE_TIME_MS, retry: false } },
    });

    let calls = 0;
    let observer: QueryObserver<number> | undefined;
    let unsub: (() => void) | undefined;

    try {
      // Node has no `window`, so TanStack Query treats it as SSR and disables timers unless overridden.
      environmentManager.setIsServer(() => false);
      configureNativeFocusManager(fake.appState, focusManager);
      queryClient.mount();

      observer = new QueryObserver(queryClient, {
        queryKey: ["auto-refresh-screen"],
        queryFn: async () => ++calls,
        refetchInterval: getScreenAutoRefreshInterval(true, true, 25),
        refetchIntervalInBackground: false,
      });
      unsub = observer.subscribe(() => {});

      await delay(95);
      const callsWhileActiveAndFocused = calls;
      assert.ok(
        callsWhileActiveAndFocused >= 2,
        `expected >= 2 calls while active and focused, got ${callsWhileActiveAndFocused}`
      );

      // Backgrounding pauses polling even while the observer remains mounted.
      fake.emit("background");
      const callsAtBackground = calls;
      await delay(85);
      assert.equal(calls, callsAtBackground);

      // Returning to active resumes polling.
      fake.emit("active");
      await delay(85);
      assert.ok(
        calls > callsAtBackground,
        `expected polling to resume after returning active (${calls} vs ${callsAtBackground})`
      );

      // Blurring the screen disables the interval completely.
      observer.setOptions({
        queryKey: ["auto-refresh-screen"],
        queryFn: async () => ++calls,
        refetchInterval: getScreenAutoRefreshInterval(false, true, 25),
        refetchIntervalInBackground: false,
      });
      await delay(10);
      const callsAfterBlur = calls;
      await delay(85);
      assert.equal(calls, callsAfterBlur);
    } finally {
      unsub?.();
      observer?.destroy();
      queryClient.unmount();
      queryClient.clear();
      resetFocusManager();
      environmentManager.setIsServer(() => prevIsServer);
    }
  });
});
