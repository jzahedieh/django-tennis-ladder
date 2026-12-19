export function buildLadderSeasonExportPath(
  year: number,
  seasonRound: number
): string {
  return `/v1/ladder/seasons/${year}/round/${seasonRound}/export/`;
}

export function buildCompetitionEditionExportPath(
  competitionSlug: string,
  year: number
): string {
  return `/v1/competitions/organiser/competitions/${encodeURIComponent(
    competitionSlug
  )}/${year}/export/`;
}

function sanitizeDownloadFilename(raw: string, fallback: string): string {
  const stripped = raw
    .replace(/[\r\n\0]/g, "")
    .split(/[\\/]/)
    .pop()
    ?.trim();
  if (!stripped || stripped === "." || stripped === "..") {
    return fallback;
  }
  return stripped;
}

/**
 * Parse a Content-Disposition header value into a safe local filename.
 * Prefers RFC 5987 filename*=UTF-8''... over filename="..." or filename=...
 */
export function parseContentDispositionFilename(
  header: string | null | undefined,
  fallback: string
): string {
  if (!header || !header.trim()) {
    return fallback;
  }

  const extMatch = /filename\*\s*=\s*([^;]+)/i.exec(header);
  if (extMatch) {
    let rawVal = extMatch[1].trim();
    const quoted = /^"(.*)"$/.exec(rawVal);
    if (quoted) rawVal = quoted[1];
    const parts = rawVal.split("''");
    const encoded = parts.length >= 2 ? parts.slice(1).join("''") : rawVal;
    try {
      const decoded = decodeURIComponent(encoded);
      return sanitizeDownloadFilename(decoded, fallback);
    } catch {
      return sanitizeDownloadFilename(encoded, fallback);
    }
  }

  const quotedMatch = /filename\s*=\s*"((?:\\.|[^"\\])*)"/i.exec(header);
  if (quotedMatch) {
    const unescaped = quotedMatch[1].replace(/\\(.)/g, "$1");
    return sanitizeDownloadFilename(unescaped, fallback);
  }

  const bareMatch = /filename\s*=\s*([^;\s]+)/i.exec(header);
  if (bareMatch) {
    return sanitizeDownloadFilename(bareMatch[1], fallback);
  }

  return fallback;
}
