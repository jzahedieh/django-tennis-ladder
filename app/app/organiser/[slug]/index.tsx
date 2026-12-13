import { useLocalSearchParams } from "expo-router";
import React from "react";

import { CompetitionOrganiserWorkspace } from "../../../src/components/organiser/CompetitionOrganiserWorkspace";

export default function CompetitionOrganiserSlugScreen() {
  const params = useLocalSearchParams<{ slug?: string | string[] }>();
  const rawSlug = Array.isArray(params.slug) ? params.slug[0] : params.slug;
  const slug = rawSlug ? decodeURIComponent(rawSlug).trim() : "brookside";
  return <CompetitionOrganiserWorkspace competitionSlug={slug} />;
}
