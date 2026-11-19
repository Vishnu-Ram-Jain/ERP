/**
 * Shared shell measurements. The header is sticky and its height depends on the
 * breakpoint, so pages that size a scroll area to the window read it from here
 * (or from the --silvix-header-h CSS variable that AppLayout keeps current).
 */
export const DESKTOP_MIN_WIDTH = 992; // AntD "lg" breakpoint
export const UTILITY_HEADER_H = 56;
export const PRIMARY_NAV_H = 46;
export const DESKTOP_HEADER_H = UTILITY_HEADER_H + PRIMARY_NAV_H; // 102
export const MOBILE_HEADER_H = UTILITY_HEADER_H; // 56

export function isDesktopWidth(width = typeof window !== "undefined" ? window.innerWidth : DESKTOP_MIN_WIDTH): boolean {
  return width >= DESKTOP_MIN_WIDTH;
}

export function currentHeaderHeight(): number {
  return isDesktopWidth() ? DESKTOP_HEADER_H : MOBILE_HEADER_H;
}
