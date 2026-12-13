import React from "react";

import { useCompetitions } from "../../../src/competitions/CompetitionContext";
import { CompetitionOrganiserWorkspace } from "../../../src/components/organiser/CompetitionOrganiserWorkspace";

export default function BrooksideOrganiserScreen() {
  const { competitions } = useCompetitions();
  const handicapSlug =
    competitions.find((c) => c.competition_type === "handicap")?.slug ??
    "brookside";
  return <CompetitionOrganiserWorkspace competitionSlug={handicapSlug} />;
}
