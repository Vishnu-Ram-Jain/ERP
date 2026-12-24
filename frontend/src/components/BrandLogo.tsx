import { useState } from "react";
import { BASE_URL } from "@/core/api";

/** Mayuri 360 branding (owner 2026-12-24). */
export const APP_NAME = "Mayuri 360";
export const APP_SHORT_NAME = "M360";
export const APP_TAGLINE = "One unified platform for the entire business";

/** The shop logo of Bill Print Configuration, served without sign-in (D1). */
export const BRAND_LOGO_URL = `${BASE_URL}/branding/logo`;

/**
 * The shop logo, or an "M" tile when no logo is uploaded or it cannot be loaded. ``size`` is the tile's height in
 * pixels; a logo keeps its own proportions within ``size`` × ``size * 3``.
 */
export function BrandLogo({ size, tileColor, letterColor, radius }: {
  size: number; tileColor: string; letterColor: string; radius?: number;
}) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return (
      <span
        aria-label={APP_NAME}
        style={{
          width: size, height: size, borderRadius: radius ?? Math.round(size / 4), background: tileColor, color: letterColor,
          display: "grid", placeItems: "center", fontWeight: 800, fontSize: Math.round(size * 0.53), flexShrink: 0,
        }}
      >
        M
      </span>
    );
  }
  return (
    <img
      src={BRAND_LOGO_URL}
      alt="Shop logo"
      onError={() => setFailed(true)}
      style={{ height: size, maxWidth: size * 3, objectFit: "contain", flexShrink: 0, display: "block" }}
    />
  );
}
