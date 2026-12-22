import { Suspense, useEffect, useMemo, useState } from "react";
import { Outlet, useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { navHistory } from "@/core/navHistory";
import {
  Avatar,
  Button,
  Dropdown,
  Grid,
  Layout,
  Select,
  Tag,
  Typography,
} from "antd";
import { LogoutOutlined, MenuOutlined, ShopOutlined, UserOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import { useAuth } from "@/core/auth";
import { LiveRateWidget } from "./LiveRateWidget";
import { FailedDialogHost } from "./FailedDialog";
import { PageLoading } from "./PageLoading";
import { BRAND } from "@/theme";
import { findActive, flattenNav, visibleNav } from "./navigation/navConfig";
import { TopNav } from "./navigation/TopNav";
import { MobileNav } from "./navigation/MobileNav";
import { NavSearch } from "./navigation/NavSearch";
import {
  DESKTOP_HEADER_H,
  MOBILE_HEADER_H,
  UTILITY_HEADER_H,
  isDesktopWidth,
} from "./navigation/layoutMetrics";

const { Content } = Layout;

interface Branch {
  id: number;
  code: string;
  name: string;
}

function Brand({ onDark = false }: { onDark?: boolean }) {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 10 }}>
      <span
        style={{
          width: 34,
          height: 34,
          borderRadius: 9,
          background: BRAND.gold,
          color: BRAND.sidebarBg,
          display: "grid",
          placeItems: "center",
          fontWeight: 800,
          fontSize: 18,
          flexShrink: 0,
        }}
      >
        S
      </span>
      <span style={{ fontSize: 20, fontWeight: 700, letterSpacing: 0.5, color: onDark ? "#fff" : BRAND.ink }}>
        Silvix
      </span>
    </span>
  );
}

/**
 * Application shell: a white utility header and, on desktop, the emerald primary
 * navigation below it. Both rows are sticky together. Below 992px the navigation moves
 * into a left drawer opened by the hamburger button.
 */
export function AppLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const navType = useNavigationType();
  // Feeds the shared Back button (core/navHistory.ts).
  useEffect(() => {
    navHistory.record({ key: location.key, path: location.pathname + location.search }, navType);
  }, [location.key, location.pathname, location.search, navType]);
  const { user, logout, can } = useAuth();
  const screens = Grid.useBreakpoint();
  // useBreakpoint is empty on the very first render; fall back to the window width.
  const isDesktop = screens.lg ?? isDesktopWidth();
  const [drawerOpen, setDrawerOpen] = useState(false);

  const { data: branches } = useQuery({
    queryKey: ["branches"],
    queryFn: async () => (await api.get<Branch[]>("/branches")).data,
    staleTime: 5 * 60_000,
  });

  // Navigation the user may see (permission-aware; see navConfig).
  const modules = useMemo(() => visibleNav(can), [user]); // eslint-disable-line react-hooks/exhaustive-deps
  const leaves = useMemo(() => flattenNav(modules), [modules]);
  const active = useMemo(() => findActive(location.pathname, modules), [location.pathname, modules]);

  // Pages that size scroll areas to the window read the header height from this.
  useEffect(() => {
    document.documentElement.style.setProperty(
      "--silvix-header-h", `${isDesktop ? DESKTOP_HEADER_H : MOBILE_HEADER_H}px`,
    );
  }, [isDesktop]);

  // Leaving the small-screen layout closes the drawer.
  useEffect(() => {
    if (isDesktop) setDrawerOpen(false);
  }, [isDesktop]);

  const branchSelect = (
    <Select
      value={branches?.[0]?.id}
      style={{ minWidth: 190, width: isDesktop ? undefined : "100%" }}
      // Filled (light grey) in the white header; outlined (white) on the dark drawer.
      variant={isDesktop ? "filled" : "outlined"}
      aria-label="Branch"
      options={(branches ?? []).map((b) => ({
        value: b.id,
        label: (
          <span>
            <ShopOutlined style={{ marginRight: 8, color: BRAND.primary }} />
            Branch: {b.name}
          </span>
        ),
      }))}
      // Single branch today; kept as a dropdown for the future.
    />
  );

  const userMenu = {
    items: [
      {
        key: "role",
        label: (
          <div style={{ padding: "2px 0" }}>
            <div style={{ fontWeight: 600 }}>{user?.full_name || user?.username}</div>
            <Tag style={{ marginTop: 4, color: "#A9822F", background: "rgba(198,161,91,0.15)", border: "none" }}>
              {user?.role}
            </Tag>
          </div>
        ),
        disabled: true,
      },
      { type: "divider" as const },
      {
        key: "logout",
        icon: <LogoutOutlined />,
        label: "Log out",
        onClick: () => {
          logout();
          navigate("/login");
        },
      },
    ],
  };

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <div className="silvix-header" style={{ position: "sticky", top: 0, zIndex: 100 }}>
        <header
          className="silvix-utility"
          style={{ height: UTILITY_HEADER_H, padding: isDesktop ? "0 24px" : "0 12px" }}
        >
          <div className="silvix-utility-left">
            {!isDesktop && (
              <Button
                type="text"
                aria-label="Open navigation menu"
                icon={<MenuOutlined style={{ fontSize: 18 }} />}
                onClick={() => setDrawerOpen(true)}
              />
            )}
            <span
              role="link"
              tabIndex={0}
              onClick={() => navigate("/")}
              onKeyDown={(e) => e.key === "Enter" && navigate("/")}
              style={{ cursor: "pointer" }}
              aria-label="Silvix home"
            >
              <Brand />
            </span>
            {isDesktop && (
              <div style={{ marginLeft: 16 }}>
                <NavSearch leaves={leaves} width={280} />
              </div>
            )}
          </div>

          <div className="silvix-utility-right" style={{ gap: isDesktop ? 20 : 10 }}>
            {isDesktop && branchSelect}
            <LiveRateWidget compact={!isDesktop} />
            <Dropdown menu={userMenu} trigger={["click"]} placement="bottomRight">
              <div
                role="button"
                tabIndex={0}
                aria-label="Account menu"
                style={{ display: "flex", alignItems: "center", gap: 10, cursor: "pointer" }}
              >
                <Avatar style={{ background: BRAND.primary }} icon={<UserOutlined />} />
                {isDesktop && (
                  <Typography.Text strong>{user?.full_name || user?.username}</Typography.Text>
                )}
              </div>
            </Dropdown>
          </div>
        </header>
        {isDesktop && <TopNav modules={modules} active={active} />}
      </div>

      {!isDesktop && (
        <MobileNav
          open={drawerOpen}
          onClose={() => setDrawerOpen(false)}
          modules={modules}
          leaves={leaves}
          active={active}
          branch={branchSelect}
          brand={<Brand onDark />}
        />
      )}

      <Content style={{ margin: isDesktop ? 24 : 12, minWidth: 0 }}>
        {/* The menu stays visible while a page's code loads. */}
        <Suspense fallback={<PageLoading />}>
          <Outlet />
        </Suspense>
        <FailedDialogHost />
      </Content>
    </Layout>
  );
}
