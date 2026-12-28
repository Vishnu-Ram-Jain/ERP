import type { ReactNode } from "react";
import {
  AppstoreOutlined,
  AuditOutlined,
  BarChartOutlined,
  DashboardOutlined,
  FileTextOutlined,
  IdcardOutlined,
  SettingOutlined,
  ShopOutlined,
  SafetyCertificateOutlined,
  ShoppingCartOutlined,
} from "@ant-design/icons";

/**
 * The ONE navigation configuration: the desktop mega menu, the mobile drawer and the
 * menu search are all built from it. Paths are the existing routes (see App.tsx);
 * the menu never invents a route.
 *
 * ``perms``: the page is shown when the user holds ANY of these codes. Each list
 * mirrors what the page's own API calls require on the backend (see the router
 * ``require_permission`` declarations), e.g. Purity lists via /metal-rates/purities,
 * which accepts product_meta:read OR metal_rate:read.
 * ``requires``: codes the user must ALL hold, for a page whose workflow needs several
 * permissions to be completed (checked in addition to ``perms``).
 * Hiding an item is a UI convenience only: the backend still authorises every request.
 *
 * ``soon``: a "Coming soon" placeholder page (no API). It is shown inside a module the
 * user can see, marked "Soon", and navigates exactly as before.
 */
export interface NavLeaf {
  path: string;
  label: string;
  perms?: string[];
  /** Every one of these is needed (AND), in addition to ``perms``. */
  requires?: string[];
  soon?: boolean;
  /** Shown only while the shop has more than one branch. */
  branches?: boolean;
  /** Which of the small numbers of the menu stands beside it. */
  count?: "to_receive" | "cash_to_receive";
}

export type NavCounts = Partial<Record<NonNullable<NavLeaf["count"]>, number>>;

export interface NavGroup {
  /** Organisational heading in the mega menu (not a page). */
  title?: string;
  items: NavLeaf[];
  /** Lay this group's items out in two columns (long groups). */
  twoColumns?: boolean;
}

export interface NavModule {
  key: string;
  label: string;
  icon: ReactNode;
  /** Direct-navigation module (no dropdown). */
  path?: string;
  perms?: string[];
  groups?: NavGroup[];
  /** Wide, multi-column panel. */
  mega?: boolean;
}

const RATE_READ = ["metal_rate:read", "metal_rate:manage"];
const META_READ = ["product_meta:read"];
/** Who may open the Coupon Code screen. */
export const COUPON_LOTS = ["coupon:read", "coupon:generate", "coupon:print", "coupon:edit", "coupon:cancel", "coupon:cancel_printed"];

export const NAV: NavModule[] = [
  { key: "dashboard", label: "Dashboard", icon: <DashboardOutlined />, path: "/" },
  {
    key: "products",
    label: "Products",
    icon: <AppstoreOutlined />,
    mega: true,
    groups: [
      {
        title: "Inventory & Stock",
        items: [
          { path: "/products/products/inventory", label: "Inventory", perms: ["inventory:read"] },
          // Tagging from a receipt: loading the receipt (GET /inventory/receipt/{no})
          // needs inventory:read and tagging it (POST /inventory/tag) needs
          // inventory:create, so the page is only usable with BOTH. Purity and section
          // are taken from the purchase line by the backend, so no other code is needed.
          { path: "/products/products/add", label: "Add", requires: ["inventory:read", "inventory:create"] },
          // Saving needs inventory:create (POST /inventory). The form's classification
          // lists (category, subcategory, purity, section, label) come from product
          // master data (product_meta:read), so without it items could only be saved
          // unclassified. Dealer is optional on the form and in the API, so dealer:read
          // is not required.
          {
            path: "/products/products/non-tag-entry",
            label: "Non-Tag Entry",
            requires: ["inventory:create", "product_meta:read"],
          },
          { path: "/stock-transfers", label: "Stock Transfer", perms: ["stock_transfer:read"], branches: true, count: "to_receive" },
          { path: "/products/products/import", label: "Product Import", soon: true },
        ],
      },
      {
        title: "Operations",
        items: [
          { path: "/products/non-sale", label: "Non Sale", soon: true },
          { path: "/products/repair", label: "Repair Details", soon: true },
        ],
      },
      {
        title: "Master Data",
        twoColumns: true,
        items: [
          { path: "/products/meta/product-type", label: "Product Type", perms: META_READ },
          { path: "/products/meta/product-rate", label: "Product Rate", perms: RATE_READ },
          { path: "/products/meta/metal-standards", label: "Metal Standards", perms: META_READ },
          { path: "/products/meta/purity", label: "Purity", perms: ["product_meta:read", "metal_rate:read"] },
          { path: "/products/meta/category", label: "Category", perms: META_READ },
          { path: "/products/meta/subcategory", label: "Subcategory", perms: META_READ },
          { path: "/products/meta/section", label: "Section", perms: META_READ },
          { path: "/products/meta/hsn", label: "HSN", perms: META_READ },
          { path: "/products/meta/specifications", label: "Specifications", perms: META_READ },
        ],
      },
    ],
  },
  {
    key: "customer",
    label: "Customer",
    icon: <IdcardOutlined />,
    groups: [{ items: [{ path: "/customers", label: "Customer Details", perms: ["customer:read"] }] }],
  },
  {
    key: "dealer",
    label: "Dealer",
    icon: <ShopOutlined />,
    groups: [
      {
        items: [
          { path: "/dealers", label: "Dealer Details", perms: ["dealer:read"] },
          { path: "/dealers-purchase-invoice", label: "Purchase Invoice", soon: true },
          { path: "/dealers-purchase", label: "Purchase", perms: ["purchase:read"] },
          { path: "/dealers-approved-list", label: "Dealer Approved List", soon: true },
          { path: "/dealers-transaction", label: "Dealer Transaction", perms: ["dealer_transaction:read", "dealer_transaction:create"] },
          { path: "/purchase-returns", label: "Purchase Return", perms: ["purchase_return:read", "purchase_return:create"] },
        ],
      },
    ],
  },
  {
    key: "sales",
    label: "Sales",
    icon: <ShoppingCartOutlined />,
    groups: [
      {
        items: [
          { path: "/sales", label: "Sales", perms: ["sale:read", "sale:create"] },
          { path: "/sales/sold-items", label: "Sold Items", perms: ["sale:read"] },
          { path: "/sales/pending-payments", label: "Pending Payments", perms: ["sale:read"] },
          { path: "/products/orders", label: "Product Orders", perms: ["order:read"] },
          { path: "/sales/old-silver-process", label: "Old Silver Process", perms: ["old_silver:read", "old_silver:process"] },
          { path: "/sales/whatsapp-history", label: "WhatsApp History", perms: ["whatsapp_history:read"] },
        ],
      },
    ],
  },
  {
    key: "schemes",
    label: "Savings Scheme",
    icon: <SafetyCertificateOutlined />,
    groups: [
      {
        items: [
          { path: "/schemes", label: "Customer Savings", perms: ["scheme:read"] },
          { path: "/schemes/enrol", label: "New Enrolment", perms: ["scheme:enrol"], requires: ["scheme:read"] },
          { path: "/schemes/types", label: "Scheme Types", perms: ["scheme:read"] },
        ],
      },
    ],
  },
  {
    key: "expenses",
    label: "Expenses",
    icon: <FileTextOutlined />,
    groups: [
      {
        items: [
          { path: "/expenses", label: "Expenses", perms: ["expense:read"] },
          { path: "/expenses/categories", label: "Expense Category", perms: ["expense:read", "expense:create", "expense:edit", "expense_meta:manage"] },
          { path: "/expenses/categories?tab=subcategories", label: "Expense Subcategory", perms: ["expense:read", "expense:create", "expense:edit", "expense_meta:manage"] },
        ],
      },
    ],
  },
  {
    key: "reports",
    label: "Reports",
    icon: <BarChartOutlined />,
    groups: [
      {
        title: "Financial",
        items: [
          { path: "/reports/profit-loss", label: "Profit & Loss", perms: ["report:profit_loss"] },
          // Day Book: each source needs its own read permission (owner 2026-12-19; no new permission).
          { path: "/reports/day-book", label: "Day Book", perms: ["sale:read", "dealer_transaction:read", "purchase:read", "expense:read"] },
          { path: "/cash-book", label: "Cash Book", perms: ["cash_book:read"] },
          { path: "/cash-transfers", label: "Cash Transfer", perms: ["cash_transfer:read"], branches: true, count: "cash_to_receive" },
          { path: "/reports/across-branches", label: "For other branches", perms: ["sale:read", "order:read", "scheme:read", "dealer_transaction:read"], branches: true },
          { path: "/reports/expenses", label: "Expense Report", perms: ["expense:read"] },
        ],
      },
      {
        title: "Sales",
        items: [
          { path: "/reports/sales", label: "Sales Report", perms: ["sale:read"] },
          { path: "/reports/employee-sales", label: "Employee Sales", perms: ["sale:read"] },
          { path: "/reports/customer-outstanding", label: "Customer Outstanding", perms: ["sale:read"] },
          { path: "/reports/product-orders", label: "Product Orders", perms: ["order:read"] },
        ],
      },
      {
        title: "Purchase and Dealer",
        items: [
          { path: "/reports/purchases", label: "Purchase Report", perms: ["purchase:read"] },
          { path: "/reports/dealer-ledger", label: "Dealer Ledger", perms: ["dealer:read"] },
          { path: "/reports/dealer-ledger-account", label: "Dealer Ledger Account", perms: ["dealer:read"] },
          { path: "/reports/dealer-outstanding", label: "Dealer Outstanding", perms: ["dealer:read"] },
        ],
      },
      {
        title: "Inventory",
        items: [
          { path: "/reports/stock", label: "Stock Report", perms: ["inventory:read"] },
          { path: "/reports/stock-ageing", label: "Stock Ageing", perms: ["inventory:read"] },
          { path: "/reports/old-silver", label: "Old Silver Register", perms: ["old_silver:read"] },
          { path: "/reports/shop-metal", label: "Shop Metal Stock Report", perms: ["shop_metal:read"] },
        ],
      },
      {
        // Savings Scheme (owner 2026-12-23): report:scheme, never given to employees automatically.
        title: "Savings Scheme",
        items: [
          { path: "/reports/scheme/collections", label: "Scheme Collections", perms: ["report:scheme"] },
          { path: "/reports/scheme/active", label: "Active Schemes", perms: ["report:scheme"] },
          { path: "/reports/scheme/pending", label: "Pending Instalments", perms: ["report:scheme"] },
          { path: "/reports/scheme/maturity", label: "Maturity Due", perms: ["report:scheme"] },
          { path: "/reports/scheme/closures", label: "Scheme Closures", perms: ["report:scheme"] },
          { path: "/reports/scheme/disbursements", label: "Disbursement Register", perms: ["report:scheme"] },
          { path: "/reports/scheme/unused", label: "Unused Disbursements", perms: ["report:scheme"] },
          { path: "/reports/scheme/gifts", label: "Gift Register", perms: ["report:scheme"] },
          { path: "/reports/scheme/employees", label: "Employee Performance", perms: ["report:scheme"] },
          { path: "/reports/scheme/liability", label: "Scheme Liability", perms: ["report:scheme"] },
        ],
      },
      // Moved from Utility by the owner 2026-12-24 (page, path and permissions unchanged).
      { title: "Coupons", items: [
        { path: "/utility/coupons/report", label: "Coupon Report", perms: COUPON_LOTS },
      ] },
    ],
  },
  {
    // GST Phase 1B (owner 2026-12-26): the Admin and the Accountant role; employees do not see it.
    key: "gst",
    label: "GST",
    icon: <AuditOutlined />,
    groups: [{ items: [
      { path: "/gst", label: "GST Overview", perms: ["gst:read"] },
      { path: "/gst/registers", label: "GST Registers", perms: ["gst:read"] },
      { path: "/gst/returns", label: "GST Returns", perms: ["gst:read"] },
      { path: "/gst/reconciliation", label: "GST Reconciliation", perms: ["gst:read"] },
      { path: "/gst/periods", label: "GST Periods", perms: ["gst:read"] },
    ] }],
  },
  {
    key: "settings",
    label: "Settings",
    icon: <SettingOutlined />,
    // Rates and HR sit under Settings (owner 2026-12-20); their pages and permissions are unchanged.
    groups: [
      { title: "Shop", items: [{ path: "/settings/branches", label: "Branches", perms: ["branch:manage"] }] },
      { title: "Rates", items: [{ path: "/metal-rates", label: "Silver Rate", perms: RATE_READ }] },
      { title: "HR", items: [
        { path: "/employees", label: "Employee Details", perms: ["employee:read"] },
        { path: "/settings/logins", label: "Logins", perms: ["user:manage"] },
      ] },
      // Moved here by the owner 2026-12-22 (pages, paths and permissions unchanged).
      { title: "Stock", items: [
        { path: "/sales/shop-metal-stock", label: "Shop Metal Stock", perms: ["shop_metal:read", "shop_metal:adjust"] },
        { path: "/products/section-transfer", label: "Section Transfer", soon: true },
      ] },
      { title: "Sales", items: [
        { path: "/settings/sales-config", label: "Sales Configuration", perms: ["print_settings:manage"] },
      ] },
      { title: "Tax", items: [{ path: "/settings/gst", label: "GST", perms: ["gst:read"] }] },
      { title: "Print", items: [
        { path: "/settings/bill-print", label: "Bill Print Configuration", perms: ["print_settings:manage"] },
        { path: "/settings/return-print", label: "Return Note Print Configuration", perms: ["print_settings:manage"] },
        { path: "/settings/tag-print", label: "Tag Print Configuration", perms: ["tag_print_settings:manage"] },
        { path: "/settings/tag-print-approval", label: "Tag Print Approval", perms: ["tag_print_physical:confirm", "tag_print_physical:accept"], requires: ["tag_print_settings:manage"] },
        { path: "/settings/coupon-code", label: "Coupon Code Configuration", perms: ["coupon_settings:manage", "print_settings:manage"] },
      ] },
      // Moved from Utility by the owner 2026-12-24 (pages, paths and permissions unchanged); Find Coupon is a popup
      // on both screens, and its old address /utility/coupons/find opens it.
      { title: "Coupons", items: [
        { path: "/utility/coupons", label: "Coupon Code", perms: COUPON_LOTS },
        { path: "/utility/coupons/redemptions", label: "Coupon Redemptions", perms: ["coupon_history:read"] },
      ] },
      { title: "Messaging", items: [
        { path: "/settings/whatsapp", label: "WhatsApp Integration", perms: ["whatsapp_settings:manage"] },
      ] },
    ],
  },
];

type Can = (...codes: string[]) => boolean;

const allowed = (leaf: Pick<NavLeaf, "perms" | "requires">, can: Can) =>
  (!leaf.perms?.length || can(...leaf.perms)) && (leaf.requires ?? []).every((code) => can(code));

/**
 * The navigation this user may see. A dropdown module is shown only when the user can
 * open at least one of its real pages; its "Soon" placeholders are shown with it.
 */
export function visibleNav(can: Can, severalBranches = false): NavModule[] {
  const out: NavModule[] = [];
  for (const m of NAV) {
    if (m.path) {
      if (allowed(m, can)) out.push(m);
      continue;
    }
    const groups = (m.groups ?? [])
      .map((g) => ({ ...g, items: g.items.filter((i) => (!i.branches || severalBranches) && (i.soon || allowed(i, can))) }))
      .filter((g) => g.items.length > 0);
    const hasRealPage = groups.some((g) => g.items.some((i) => !i.soon));
    if (hasRealPage) out.push({ ...m, groups });
  }
  return out;
}

export interface FlatLeaf extends NavLeaf {
  moduleKey: string;
  /** "Module › Group" for search results. */
  trail: string;
}

/** Every destination (direct modules included), with its parent trail. */
export function flattenNav(modules: NavModule[]): FlatLeaf[] {
  const out: FlatLeaf[] = [];
  for (const m of modules) {
    if (m.path) {
      out.push({ path: m.path, label: m.label, perms: m.perms, moduleKey: m.key, trail: "" });
      continue;
    }
    for (const g of m.groups ?? []) {
      for (const i of g.items) {
        out.push({ ...i, moduleKey: m.key, trail: [m.label, g.title].filter(Boolean).join(" › ") });
      }
    }
  }
  return out;
}

export interface ActiveNav {
  moduleKey?: string;
  path?: string;
}

/**
 * Which module and destination the current URL belongs to: the LONGEST destination
 * path that equals the URL or is a whole-segment prefix of it, so detail/edit/add
 * pages light up their parent (/dealers/12/edit -> Dealer Details) while siblings
 * that merely share characters stay apart (/dealers-purchase-invoice is not
 * /dealers-purchase). The dashboard ("/") only matches exactly.
 */
export function findActive(pathname: string, modules: NavModule[]): ActiveNav {
  let best: FlatLeaf | undefined;
  for (const leaf of flattenNav(modules)) {
    const hit =
      leaf.path === "/"
        ? pathname === "/"
        : pathname === leaf.path || pathname.startsWith(`${leaf.path}/`);
    if (hit && (!best || leaf.path.length > best.path.length)) best = leaf;
  }
  return best ? { moduleKey: best.moduleKey, path: best.path } : {};
}
