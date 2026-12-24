import { test } from "node:test";
import assert from "node:assert/strict";
import { COUPON_LOTS, NAV, findActive, flattenNav, visibleNav } from "../src/components/navigation/navConfig.tsx";
import { findCouponTarget } from "../src/features/coupons/couponRules.ts";

// Owner 2026-12-24: Coupon Report under Reports → Coupons; Coupon Code and Coupon Redemptions under Settings → Coupons;
// Find Coupon is a popup (no menu entry); the Utility menu is gone. Paths and permissions are unchanged.
const holder = (codes: string[]) => (...need: string[]) => need.some((c) => codes.includes(c));
const where = (modules = NAV) => Object.fromEntries(flattenNav(modules).map((l) => [l.label, `${l.moduleKey} › ${l.trail}`]));

test("coupon screens sit under Reports and Settings, and Utility is gone", () => {
  assert.equal(NAV.some((m) => m.key === "utility"), false);
  const w = where();
  assert.equal(w["Coupon Report"], "reports › Reports › Coupons");
  assert.equal(w["Coupon Code"], "settings › Settings › Coupons");
  assert.equal(w["Coupon Redemptions"], "settings › Settings › Coupons");
  assert.equal(w["Coupon Code Configuration"], "settings › Settings › Print");
  assert.equal(w["Find Coupon"], undefined);
  const paths = Object.fromEntries(flattenNav(NAV).map((l) => [l.label, l.path]));
  assert.deepEqual([paths["Coupon Code"], paths["Coupon Report"], paths["Coupon Redemptions"]],
    ["/utility/coupons", "/utility/coupons/report", "/utility/coupons/redemptions"]);
});

test("each coupon entry keeps its permissions", () => {
  const leaf = (label: string) => flattenNav(NAV).find((l) => l.label === label)!;
  assert.deepEqual(leaf("Coupon Code").perms, COUPON_LOTS);
  assert.deepEqual(leaf("Coupon Report").perms, COUPON_LOTS);
  assert.deepEqual(leaf("Coupon Redemptions").perms, ["coupon_history:read"]);
  // Who sees what: lots only, history only, nothing.
  const seen = (codes: string[]) => flattenNav(visibleNav(holder(codes))).map((l) => l.label).filter((l) => /Coupon/.test(l));
  assert.deepEqual(seen(["coupon:read"]), ["Coupon Report", "Coupon Code"]);
  assert.deepEqual(seen(["coupon_history:read"]), ["Coupon Redemptions"]);
  assert.deepEqual(seen(["sale:read"]), []);
});

test("coupon pages and old links light up the right menu", () => {
  assert.deepEqual(findActive("/utility/coupons/report", NAV), { moduleKey: "reports", path: "/utility/coupons/report" });
  assert.deepEqual(findActive("/utility/coupons/lots/4", NAV), { moduleKey: "settings", path: "/utility/coupons" });
  assert.deepEqual(findActive("/utility/coupons/redemptions", NAV), { moduleKey: "settings", path: "/utility/coupons/redemptions" });
  // The old Find Coupon address now opens the popup on Coupon Code (or Coupon Redemptions).
  assert.deepEqual(findActive("/utility/coupons/find", NAV), { moduleKey: "settings", path: "/utility/coupons" });
});

test("the old Find Coupon link opens the popup where the user can reach it", () => {
  assert.equal(findCouponTarget(true, true), "/utility/coupons?find=1");
  assert.equal(findCouponTarget(true, false), "/utility/coupons?find=1");
  assert.equal(findCouponTarget(false, true), "/utility/coupons/redemptions?find=1");
  assert.equal(findCouponTarget(false, false), "/utility/coupons?find=1");   // the server refuses the search anyway
});
