/**
 * Bundled label fonts (O-2) in the browser. The bytes come from the API
 * (`GET /api/tag-print/fonts/{file}`): the same files the server measures. Before a face is used
 * its SHA-256 is computed here and compared with the renderer manifest; a mismatch, a failed
 * download or a failed load leaves the face unregistered, and the caller refuses to draw text in
 * it (there is no generic fallback: the label CSS names only `SilvixLabel*` families).
 */
import { api } from "@/core/api";
import type { ManifestFont } from "./printTypes.ts";

export interface FontStatus {
  ready: boolean;
  /** One entry per manifest face that could not be used. */
  problems: string[];
}

const loaded = new Map<string, Promise<string | null>>();     // sha256 -> problem (null = ok)

function hex(buf: ArrayBuffer): string {
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** The API path relative to the axios base URL (`/api`). */
export function fontPath(url: string): string {
  return url.replace(/^\/api(?=\/)/, "");
}

export function faceDescriptor(f: Pick<ManifestFont, "css_weight" | "css_style" | "css_family">, sizePx = 12): string {
  return `${f.css_style === "italic" ? "italic " : ""}${f.css_weight} ${sizePx}px "${f.css_family}"`;
}

async function loadOne(f: ManifestFont): Promise<string | null> {
  try {
    const { data } = await api.get<ArrayBuffer>(fontPath(f.url), { responseType: "arraybuffer" });
    const digest = hex(await crypto.subtle.digest("SHA-256", data));
    if (digest !== f.sha256) return `${f.file}: the downloaded bytes do not match the manifest (SHA-256).`;
    const face = new FontFace(f.css_family, data, { weight: String(f.css_weight), style: f.css_style });
    await face.load();
    document.fonts.add(face);
    return null;
  } catch {
    return `${f.file}: the font could not be downloaded or loaded.`;
  }
}

/** Load and verify every manifest face (each at most once per page). */
export async function ensureLabelFonts(fonts: ManifestFont[]): Promise<FontStatus> {
  if (!fonts.length) return { ready: false, problems: ["No label font is bundled: text cannot be drawn."] };
  const results = await Promise.all(fonts.map((f) => {
    let p = loaded.get(f.sha256);
    if (!p) { p = loadOne(f); loaded.set(f.sha256, p); }
    return p;
  }));
  const problems = results.filter((r): r is string => r !== null);
  for (const f of fonts) {
    if (!problems.length && !document.fonts.check(faceDescriptor(f), "0")) {
      problems.push(`${f.file}: the browser does not report the face as available.`);
    }
  }
  return { ready: problems.length === 0, problems };
}
