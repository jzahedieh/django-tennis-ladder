import { useQuery } from "@tanstack/react-query";
import { usePathname } from "expo-router";
import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import { apiClient } from "../api/client";
import { AUTO_REFRESH_INTERVAL_MS } from "../api/queryRefresh";
import type {
  CompetitionEditionSummaryOut,
  CompetitionOut,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import {
  type CompetitionTheme,
  LADDER_THEME,
  getCompetitionTheme,
} from "../theme/competitionThemes";

interface CompetitionContextValue {
  competitions: CompetitionOut[];
  activeEditions: CompetitionEditionSummaryOut[];
  hasActiveEdition: boolean;
  isLoading: boolean;
  currentCompetitionSlug: string | null;
  currentCompetition: CompetitionOut | null;
  myCompetitorId: number | null;
  myCompetitorSlug: string | null;
  activeTheme: CompetitionTheme;
  switcherOpen: boolean;
  openSwitcher: () => void;
  closeSwitcher: () => void;
  bannerDismissed: boolean;
  isBannerDismissed: (editionId: number) => boolean;
  dismissBanner: (editionId?: number) => void;
}

const CompetitionContext = createContext<CompetitionContextValue | null>(null);

const LADDER_ROUTE_RE =
  /^\/($|index$|ladder(\/|$)|current(\/|$)|list(\/|$)|enter(\/|$)|result(\/|$)|stats(\/|$)|player(\/|$)|head_to_head(\/|$)|\d{4}\/round(\/|$))/;

export function CompetitionProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const pathname = usePathname() || "/";
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [dismissedIds, setDismissedIds] = useState<number[]>([]);
  const [persistedSlug, setPersistedSlug] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["competitions-list", user?.id ?? "anon"],
    staleTime: 60_000,
    refetchInterval: AUTO_REFRESH_INTERVAL_MS,
    refetchIntervalInBackground: false,
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/v1/competitions/");
      if (error || !data) {
        return {
          competitions: [] as CompetitionOut[],
          has_active_edition: false,
          active_editions: [] as CompetitionEditionSummaryOut[],
        };
      }
      return data;
    },
  });

  const competitions = data?.competitions ?? [];
  const activeEditions = data?.active_editions ?? [];
  const hasActiveEdition = Boolean(data?.has_active_edition && activeEditions.length > 0);

  const { data: myCompetitorProfile } = useQuery({
    queryKey: ["competitor-by-ladder-player", user?.player_id ?? 0, user?.id ?? "anon"],
    enabled: Boolean(user?.player_id),
    staleTime: 60_000,
    retry: false,
    queryFn: async () => {
      if (!user?.player_id) return null;
      const { data, response } = await apiClient.GET(
        "/v1/competitions/by-ladder-player/{player_id}/",
        {
          params: { path: { player_id: user.player_id } },
        }
      );
      if (response.status === 404 || !data) return null;
      return data;
    },
  });
  const myCompetitorId = myCompetitorProfile?.competitor?.id ?? null;
  const myCompetitorSlug = myCompetitorProfile?.competitor?.slug || null;

  const urlCompetitionSlug = useMemo(() => {
    const match = /^\/competitions\/([^/?#]+)/.exec(pathname);
    if (match) return decodeURIComponent(match[1]);
    const orgMatch = /^\/organiser\/([^/?#]+)/.exec(pathname);
    if (orgMatch) {
      const seg = decodeURIComponent(orgMatch[1]);
      if (seg === "brookside") {
        return (
          competitions.find((c) => c.competition_type === "handicap")?.slug ??
          "brookside"
        );
      }
      return seg;
    }
    return null;
  }, [pathname, competitions]);

  useEffect(() => {
    if (urlCompetitionSlug) {
      setPersistedSlug(urlCompetitionSlug);
    } else if (LADDER_ROUTE_RE.test(pathname)) {
      setPersistedSlug(null);
    }
  }, [pathname, urlCompetitionSlug]);

  const currentCompetitionSlug =
    urlCompetitionSlug ?? (LADDER_ROUTE_RE.test(pathname) ? null : persistedSlug);

  const currentCompetition = useMemo(() => {
    if (!currentCompetitionSlug) return null;
    return competitions.find((c) => c.slug === currentCompetitionSlug) ?? null;
  }, [competitions, currentCompetitionSlug]);

  const activeTheme = useMemo(() => {
    if (!currentCompetitionSlug) return LADDER_THEME;
    return getCompetitionTheme(
      currentCompetitionSlug,
      currentCompetition?.competition_type,
      currentCompetition?.accent_color
    );
  }, [currentCompetition, currentCompetitionSlug]);

  const isBannerDismissed = useCallback(
    (editionId: number) => dismissedIds.includes(editionId),
    [dismissedIds]
  );

  const bannerDismissed = useMemo(
    () =>
      activeEditions.length > 0 &&
      activeEditions.every((e) => dismissedIds.includes(e.id)),
    [activeEditions, dismissedIds]
  );

  const openSwitcher = useCallback(() => setSwitcherOpen(true), []);
  const closeSwitcher = useCallback(() => setSwitcherOpen(false), []);
  const dismissBanner = useCallback(
    (editionId?: number) => {
      if (editionId !== undefined) {
        setDismissedIds((prev) =>
          prev.includes(editionId) ? prev : [...prev, editionId]
        );
      } else {
        const allIds = activeEditions.map((e) => e.id);
        setDismissedIds((prev) => Array.from(new Set([...prev, ...allIds])));
      }
    },
    [activeEditions]
  );

  return (
    <CompetitionContext.Provider
      value={{
        competitions,
        activeEditions,
        hasActiveEdition,
        isLoading,
        currentCompetitionSlug,
        currentCompetition,
        myCompetitorId,
        myCompetitorSlug,
        activeTheme,
        switcherOpen,
        openSwitcher,
        closeSwitcher,
        bannerDismissed,
        isBannerDismissed,
        dismissBanner,
      }}
    >
      {children}
    </CompetitionContext.Provider>
  );
}

export function useCompetitions(): CompetitionContextValue {
  const ctx = useContext(CompetitionContext);
  if (!ctx) {
    throw new Error("useCompetitions must be used inside CompetitionProvider");
  }
  return ctx;
}
