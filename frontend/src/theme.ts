import type { ThemeConfig } from "antd";

/**
 * Dark Emerald Premium — the single design system for the whole ERP.
 *
 * Deep emerald navigation, light ivory content, champagne-gold as a restrained
 * premium accent, subtle silver/gray for secondary UI. One ConfigProvider theme
 * drives colours, buttons, inputs, tables, cards, tabs, pagination and links
 * consistently across every module.
 */
export const BRAND = {
  primary: "#0E7A56", // emerald — primary actions, links, focus
  primaryDark: "#0B6244",
  gold: "#C6A15B", // champagne — premium accent / active highlight
  goldSoft: "rgba(198,161,91,0.22)",
  sidebarBg: "#0A3B2C", // deep emerald navigation
  sidebarText: "rgba(255,255,255,0.80)",
  ink: "#12362A", // deep emerald-ink headings
  surface: "#FBFAF6", // warm ivory (table headers, subtle panels)
  contentBg: "#F4F6F5",
  border: "#E7EBE8",
};

export const theme: ThemeConfig = {
  token: {
    colorPrimary: BRAND.primary,
    colorInfo: BRAND.primary,
    colorLink: BRAND.primary,
    colorLinkHover: "#12946A",
    colorSuccess: "#2E7D5B",
    colorWarning: "#C08A2E",
    colorError: "#B4433B",
    borderRadius: 8,
    borderRadiusLG: 10,
    borderRadiusSM: 6,
    fontFamily:
      "'Inter', -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif",
    colorBgLayout: BRAND.contentBg,
    colorTextHeading: BRAND.ink,
    colorText: "#243330",
    colorTextSecondary: "#5B6B63",
    colorBorderSecondary: BRAND.border,
    controlOutline: "rgba(14,122,86,0.12)",
    boxShadow: "0 1px 2px rgba(16,40,32,0.05)",
    boxShadowSecondary: "0 4px 16px rgba(16,40,32,0.08)",
    wireframe: false,
  },
  components: {
    Layout: {
      headerBg: "#ffffff",
      siderBg: BRAND.sidebarBg,
      bodyBg: BRAND.contentBg,
    },
    Menu: {
      darkItemBg: BRAND.sidebarBg,
      darkSubMenuItemBg: "transparent",
      darkPopupBg: BRAND.sidebarBg,
      darkItemColor: BRAND.sidebarText,
      darkItemHoverColor: "#ffffff",
      darkItemHoverBg: "rgba(255,255,255,0.08)",
      darkItemSelectedBg: BRAND.goldSoft,
      darkItemSelectedColor: "#F3E4C0",
      itemBorderRadius: 8,
      itemMarginInline: 8,
      itemHeight: 40,
    },
    Button: {
      borderRadius: 8,
      fontWeight: 500,
      primaryShadow: "none",
      defaultShadow: "none",
      controlHeight: 34,
    },
    Card: {
      borderRadiusLG: 10,
      colorBorderSecondary: BRAND.border,
      headerFontSize: 15,
      boxShadowTertiary: "0 1px 2px rgba(16,40,32,0.05)",
    },
    Table: {
      headerBg: BRAND.surface,
      headerColor: "#5B6B63",
      headerSplitColor: "transparent",
      headerBorderRadius: 8,
      borderColor: "#EEF1EE",
      rowHoverBg: "#F2F7F4",
      cellPaddingBlock: 9,
      cellPaddingInline: 12,
      cellFontSize: 13.5,
    },
    Input: { borderRadius: 8, activeBorderColor: BRAND.primary, hoverBorderColor: "#5FA98C" },
    InputNumber: { borderRadius: 8, activeBorderColor: BRAND.primary },
    Select: { borderRadius: 8, optionSelectedBg: "rgba(14,122,86,0.10)" },
    DatePicker: { borderRadius: 8, activeBorderColor: BRAND.primary },
    Tabs: { inkBarColor: BRAND.primary, itemSelectedColor: BRAND.primary, itemHoverColor: BRAND.primary, titleFontSize: 14 },
    Pagination: { borderRadius: 8 },
    Segmented: { itemSelectedBg: BRAND.primary, itemSelectedColor: "#ffffff", borderRadius: 8 },
    Switch: { colorPrimary: BRAND.primary },
    Modal: { borderRadiusLG: 12, titleColor: BRAND.ink },
    Tag: { borderRadiusSM: 6 },
    Divider: { colorSplit: BRAND.border },
  },
};
