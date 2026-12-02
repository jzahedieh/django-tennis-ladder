import { useQuery } from "@tanstack/react-query";
import { usePathname } from "expo-router";
import React, {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
} from "react";

import { apiClient } from "../api/client";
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
  activeTheme: CompetitionTheme;
  switcherOpen: boolean;
  openSwitcher: () => void;
  closeSwitcher: () => void;
  bannerDismissed: boolean;
  dismissBanner: () => void;
}

const CompetitionContext = createContext<CompetitionContextValue | null>(null);

export function CompetitionProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const pathname = usePathname() || "/";
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [dismissedKey, setDismissedKey] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["competitions-list", user?.id ?? "anon"],
    staleTime: 60_000,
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

  const currentCompetitionSlug = useMemo(() => {
    const match = /^\/competitions\/([^/?#]+)/.exec(pathname);
    return match ? decodeURIComponent(match[1]) : null;
  }, [pathname]);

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

  const activeKey = useMemo(
    () =>
      activeEditions
        .map((e) => e.id)
        .sort((a, b) => a - b)
        .join(","),
    [activeEditions]
  );

  const bannerDismissed = Boolean(activeKey && dismissedKey === activeKey);

  const openSwitcher = useCallback(() => setSwitcherOpen(true), []);
  const closeSwitcher = useCallback(() => setSwitcherOpen(false), []);
  const dismissBanner = useCallback(() => {
    if (activeKey) {
      setDismissedKey(activeKey);
    }
  }, [activeKey]);

  return (
    <CompetitionContext.Provider
      value={{
        competitions,
        activeEditions,
        hasActiveEdition,
        isLoading,
        currentCompetitionSlug,
        currentCompetition,
        activeTheme,
        switcherOpen,
        openSwitcher,
        closeSwitcher,
        bannerDismissed,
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
