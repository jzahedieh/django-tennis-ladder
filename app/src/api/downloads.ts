import { authenticatedFetch, extractApiError } from "./client";
import {
  buildCompetitionEditionExportPath,
  buildLadderSeasonExportPath,
  parseContentDispositionFilename,
} from "./downloadUtils";

export {
  buildCompetitionEditionExportPath,
  buildLadderSeasonExportPath,
  parseContentDispositionFilename,
};

export async function downloadAuthenticatedExcel(
  path: string,
  fallbackFilename: string
): Promise<string> {
  const res = await authenticatedFetch(path, {
    method: "GET",
  });

  if (!res.ok) {
    let detail = "Could not download Excel export.";
    try {
      const payload = await res.json();
      detail = extractApiError(payload, detail);
    } catch {
      if (res.status === 401) {
        detail = "Please sign in to download this export.";
      } else if (res.status === 403) {
        detail = "You do not have permission to download this export.";
      } else if (res.status === 404) {
        detail = "Requested export could not be found.";
      }
    }
    throw new Error(detail);
  }

  const filename = parseContentDispositionFilename(
    res.headers.get("Content-Disposition"),
    fallbackFilename
  );

  if (typeof document === "undefined" || typeof URL === "undefined") {
    throw new Error("Excel downloads are currently supported on web only.");
  }

  const blob = await res.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.rel = "noopener";
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  setTimeout(() => {
    URL.revokeObjectURL(objectUrl);
  }, 1500);

  return filename;
}
