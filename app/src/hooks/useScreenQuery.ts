import {
  type DefaultError,
  type QueryKey,
  type UseQueryOptions,
  type UseQueryResult,
  hashKey,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useIsFocused } from "expo-router";
import { useCallback, useEffect, useRef } from "react";

import {
  AUTO_REFRESH_INTERVAL_MS,
  QUERY_STALE_TIME_MS,
  type QueryFocusSnapshot,
  focusedQueryRegistry,
  getScreenAutoRefreshInterval,
  shouldRefetchOnAppFocus,
  shouldRefetchOnScreenFocus,
} from "../api/queryRefresh";

/**
 * Drop-in wrapper around TanStack Query's `useQuery` for screens rendered
 * inside an Expo Router `<Tabs>` or `<Stack>` route tree.
 *
 * - Refetches on app foregrounding only while this screen is focused.
 * - Refetches stale/invalidated/errored data when returning to this screen.
 * - Polls every 5 minutes only while this screen is focused and the app is active.
 */
export function useScreenQuery<
  TQueryFnData = unknown,
  TError = DefaultError,
  TData = TQueryFnData,
  TQueryKey extends QueryKey = QueryKey,
>(
  options: UseQueryOptions<TQueryFnData, TError, TData, TQueryKey>
): UseQueryResult<TData, TError> {
  const isFocused = useIsFocused();
  const queryClient = useQueryClient();
  const wasFocusedRef = useRef(isFocused);
  const optionsRef = useRef(options);
  optionsRef.current = options;

  const isEnabled =
    typeof options.enabled === "boolean" ? options.enabled : true;
  const serializedKey = hashKey(options.queryKey);

  useEffect(() => {
    if (!isFocused || !isEnabled) {
      return;
    }
    return focusedQueryRegistry.register(optionsRef.current.queryKey);
  }, [isFocused, isEnabled, serializedKey]);

  const defaultRefetchOnWindowFocus = useCallback(
    (query: QueryFocusSnapshot) => shouldRefetchOnAppFocus(query, isFocused),
    [isFocused]
  );

  useEffect(() => {
    const didGainFocus = !wasFocusedRef.current && isFocused;
    wasFocusedRef.current = isFocused;

    if (!didGainFocus) {
      return;
    }

    const currentOptions = optionsRef.current;
    const query = queryClient.getQueryCache().find({
      queryKey: currentOptions.queryKey,
      exact: true,
    });

    const rawEnabled = currentOptions.enabled;
    const enabled =
      typeof rawEnabled === "function"
        ? query
          ? rawEnabled(query as never)
          : true
        : (rawEnabled ?? true);

    if (!enabled) {
      return;
    }

    const staleTime =
      typeof currentOptions.staleTime === "number"
        ? currentOptions.staleTime
        : QUERY_STALE_TIME_MS;

    if (shouldRefetchOnScreenFocus(query, staleTime)) {
      void queryClient.refetchQueries({
        queryKey: currentOptions.queryKey,
        exact: true,
        type: "active",
      });
    }
  }, [isFocused, queryClient]);

  return useQuery({
    ...options,
    refetchOnWindowFocus:
      options.refetchOnWindowFocus !== undefined
        ? options.refetchOnWindowFocus
        : defaultRefetchOnWindowFocus,
    refetchInterval:
      options.refetchInterval !== undefined
        ? options.refetchInterval
        : getScreenAutoRefreshInterval(
            isFocused,
            isEnabled,
            AUTO_REFRESH_INTERVAL_MS
          ),
    refetchIntervalInBackground: options.refetchIntervalInBackground ?? false,
  });
}
