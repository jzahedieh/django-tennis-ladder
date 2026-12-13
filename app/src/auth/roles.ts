export const BROOKSIDE_ORGANISER_ROLE = "brookside_organiser";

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

/**
 * Return true if the user can record or edit match results in the given competition.
 * Matches backend `_require_handicap_or_staff`: staff/superusers can edit any competition,
 * while brookside_organiser members can edit handicap competitions (Brookside).
 */
export function canOrganiserEditCompetitionMatch(
  user: RoleUserLike | null | undefined,
  competitionType: string | null | undefined
): boolean {
  if (!user) {
    return false;
  }
  if (user.is_staff || user.is_superuser) {
    return true;
  }
  if (competitionType === "handicap") {
    return canAccessBrooksideOrganiser(user);
  }
  return false;
}
