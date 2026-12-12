import { Button } from "antd";
import type { ButtonProps } from "antd";
import { BRAND } from "@/theme";

/**
 * Champagne-gold primary CTA (e.g. "Add Purchase") — the one highlight action on
 * a page. Emerald stays for every other button; gold marks the create action.
 */
export function GoldButton({ style, ...props }: ButtonProps) {
  return (
    <Button
      {...props}
      className={`silvix-gold-btn ${props.className ?? ""}`}
      style={{
        background: BRAND.gold,
        borderColor: BRAND.gold,
        color: BRAND.sidebarBg,
        fontWeight: 600,
        ...style,
      }}
    />
  );
}
