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
