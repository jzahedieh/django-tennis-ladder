export const BROOKSIDE_ORGANISER_ROLE = "brookside_organiser";
export const CHAMPIONSHIP_ORGANISER_ROLE = "championship_organiser";

export interface RoleUserLike {
  is_staff?: boolean | null;
  is_superuser?: boolean | null;
  roles?: readonly string[] | null;
}

/** Return true if user has the brookside_organiser group or admin/staff privileges. */
export function canAccessBrooksideOrganiser(
  user: RoleUserLike | null | undefined
): boolean {
  if (!user) {
    return false;
  }
  if (user.is_staff || user.is_superuser) {
    return true;
  }
  const roles = user.roles ?? [];
  return (
    roles.includes(BROOKSIDE_ORGANISER_ROLE) || roles.includes("admin")
  );
}

/** Return true if user has the championship_organiser group or admin/staff privileges. */
export function canAccessChampionshipOrganiser(
  user: RoleUserLike | null | undefined
): boolean {
  if (!user) {
    return false;
  }
  if (user.is_staff || user.is_superuser) {
    return true;
  }
  const roles = user.roles ?? [];
  return (
    roles.includes(CHAMPIONSHIP_ORGANISER_ROLE) || roles.includes("admin")
  );
}

/** Return true if user can manage a competition of the given competition_type. */
export function canAccessCompetitionOrganiser(
  user: RoleUserLike | null | undefined,
  competitionType: string | null | undefined
): boolean {
  if (!user) {
    return false;
  }
  if (user.is_staff || user.is_superuser) {
    return true;
  }
  const roles = user.roles ?? [];
  if (roles.includes("admin")) {
    return true;
  }
  if (competitionType === "handicap") {
    return canAccessBrooksideOrganiser(user);
  }
  if (competitionType === "championship") {
    return canAccessChampionshipOrganiser(user);
  }
  return false;
}

/** Return true if user can access any competition organiser workspace. */
export function canAccessAnyCompetitionOrganiser(
  user: RoleUserLike | null | undefined
): boolean {
  return (
    canAccessBrooksideOrganiser(user) || canAccessChampionshipOrganiser(user)
  );
}

/** Return true when the full Brookside Organiser Workspace should be shown (desktop web only). */
export function canShowBrooksideOrganiserWorkspace(
  user: RoleUserLike | null | undefined,
  platformOS: string,
  isDesktop: boolean
): boolean {
  return (
    canAccessBrooksideOrganiser(user) && platformOS === "web" && isDesktop
  );
}

/** Return true when a competition's desktop web organiser workspace should be shown (desktop web only). */
export function canShowCompetitionOrganiserWorkspace(
  user: RoleUserLike | null | undefined,
  competitionType: string | null | undefined,
  platformOS: string,
  isDesktop: boolean
): boolean {
  return (
    canAccessCompetitionOrganiser(user, competitionType) &&
    platformOS === "web" &&
    isDesktop
  );
}

/** Return true when any organiser workspace link/panel should be shown (desktop web only). */
export function canShowAnyCompetitionOrganiserWorkspace(
  user: RoleUserLike | null | undefined,
  platformOS: string,
  isDesktop: boolean
): boolean {
  return (
    canAccessAnyCompetitionOrganiser(user) &&
    platformOS === "web" &&
    isDesktop
  );
}

/**
 * Return true if the user can record or edit match results in the given competition.
 * Matches backend `require_competition_organiser`: staff/superusers can edit any competition,
 * brookside_organiser members can edit handicap competitions (Brookside),
 * and championship_organiser members can edit championship competitions (Club Championships).
 */
export function canOrganiserEditCompetitionMatch(
  user: RoleUserLike | null | undefined,
  competitionType: string | null | undefined
): boolean {
  return canAccessCompetitionOrganiser(user, competitionType);
}

/** Return true if user can download the Singles Ladder Excel export (web only). */
export function canDownloadLadderExport(
  user: RoleUserLike | null | undefined,
  platformOS: string
): boolean {
  return canAccessAnyCompetitionOrganiser(user) && platformOS === "web";
}

/** Return true if user can download a competition edition Excel export (web only). */
export function canDownloadCompetitionExport(
  user: RoleUserLike | null | undefined,
  competitionType: string | null | undefined,
  platformOS: string
): boolean {
  return (
    canAccessCompetitionOrganiser(user, competitionType) &&
    platformOS === "web"
  );
}
