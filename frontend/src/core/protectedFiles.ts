import { useEffect, useState } from "react";
import { api } from "./api";

/**
 * Uploaded files (photos, documents, bill images) are served only by authenticated
 * API endpoints, so a plain <img src> / <a href> can't load them (no Authorization
 * header). These helpers fetch them with the user's token and hand the browser a
 * local object URL instead.
 */

// The API returns absolute paths ("/api/employees/1/photo"); the axios client
// already has "/api" as its base URL.
const apiPath = (url: string) => url.replace(/^\/api(?=\/)/, "");

/** Object URL for a protected image ("" while loading, if none, or on error). */
export function useProtectedFileUrl(url?: string | null): string {
  const [objectUrl, setObjectUrl] = useState("");
  useEffect(() => {
    if (!url) {
      setObjectUrl("");
      return;
    }
    let active = true;
    let created = "";
    api
      .get<Blob>(apiPath(url), { responseType: "blob" })
      .then((res) => {
        if (!active) return;
        created = URL.createObjectURL(res.data);
        setObjectUrl(created);
      })
      .catch(() => active && setObjectUrl(""));
    return () => {
      active = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [url]);
  return objectUrl;
}

/** Download a protected file under the server-provided (sanitised) filename. */
export async function downloadProtectedFile(url: string, fallbackName = "document"): Promise<void> {
  const res = await api.get<Blob>(apiPath(url), { responseType: "blob" });
  const disposition = String(res.headers["content-disposition"] ?? "");
  const name = /filename="([^"]+)"/.exec(disposition)?.[1] ?? fallbackName;
  const objectUrl = URL.createObjectURL(res.data);
  const a = document.createElement("a");
  a.href = objectUrl;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 10_000);
}
