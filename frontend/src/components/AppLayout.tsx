import { useMemo, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  AutoComplete,
  Avatar,
  Dropdown,
  Input,
  Layout,
  Menu,
  Select,
  Tag,
  Typography,
  theme as antdTheme,
} from "antd";
import {
  AppstoreOutlined,
  DatabaseOutlined,
  DashboardOutlined,
  GoldOutlined,
  LogoutOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  SearchOutlined,
  ShopOutlined,
  TeamOutlined,
  UserOutlined,
  IdcardOutlined,
} from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import { useAuth } from "@/core/auth";
import { LiveRateWidget } from "./LiveRateWidget";
import { BRAND } from "@/theme";

const { Header, Sider, Content } = Layout;

interface Branch {
  id: number;
  code: string;
  name: string;
}

interface MenuNode {
  key: string;
  label?: unknown;
  children?: MenuNode[];
}

interface FlatItem {
  path: string;
  label: string;
  trail: string;
}

/** Flatten the menu tree into every navigable (path) leaf, keeping its parent trail. */
function flattenMenu(items: MenuNode[], parents: string[] = []): FlatItem[] {
  const out: FlatItem[] = [];
  for (const it of items) {
    if (!it) continue;
    const label = typeof it.label === "string" ? it.label : "";
    if (typeof it.key === "string" && it.key.startsWith("/")) {
      out.push({ path: it.key, label, trail: parents.join(" › ") });
    }
    if (Array.isArray(it.children) && it.children.length) {
      out.push(...flattenMenu(it.children, [...parents, label]));
    }
  }
  return out;
}

export function AppLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const { user, logout } = useAuth();
  const {
    token: { colorBgContainer },
  } = antdTheme.useToken();

  const { data: branches } = useQuery({
    queryKey: ["branches"],
    queryFn: async () => (await api.get<Branch[]>("/branches")).data,
    staleTime: 5 * 60_000,
  });

  const menuItems = [
    { key: "/", icon: <DashboardOutlined />, label: "Dashboard" },
    { key: "/metal-rates", icon: <GoldOutlined />, label: "Silver Rates" },
    {
      key: "products",
      icon: <AppstoreOutlined />,
      label: "Products",
      children: [
        {
          key: "metadata",
          icon: <DatabaseOutlined />,
          label: "Meta Data",
          children: [
            { key: "/products/meta/product-type", label: "Product Type" },
            { key: "/products/meta/product-rate", label: "Product Rate" },
            { key: "/products/meta/metal-standards", label: "Metal Standards" },
            { key: "/products/meta/purity", label: "Purity" },
            { key: "/products/meta/category", label: "Category" },
            { key: "/products/meta/subcategory", label: "Subcategory" },
            { key: "/products/meta/section", label: "Section" },
            { key: "/products/meta/hsn", label: "HSN" },
            { key: "/products/meta/specifications", label: "Specifications" },
          ],
        },
        { key: "/products/non-sale", label: "Non Sale" },
        {
          key: "products-items",
          icon: <AppstoreOutlined />,
          label: "Products",
          children: [
            { key: "/products/products/add", label: "Add" },
            { key: "/products/products/non-tag-entry", label: "Non-Tag Entry" },
            { key: "/products/products/inventory", label: "Inventory" },
            { key: "/products/products/import", label: "Product Import" },
          ],
        },
        { key: "/products/find-asset", label: "Find the Asset" },
        { key: "/products/orders", label: "Product Orders" },
        { key: "/products/repair", label: "Repair Details" },
        { key: "/products/section-transfer", label: "Section Transfer" },
        { key: "/products/non-sale-section-transfer", label: "Non Sale Section Transfer" },
      ],
    },
    {
      key: "customer",
      icon: <IdcardOutlined />,
      label: "Customer",
      children: [
        { key: "/customers", label: "Customer Details" },
      ],
    },
    {
      key: "dealer",
      icon: <ShopOutlined />,
      label: "Dealer",
      children: [
        { key: "/dealers", label: "Dealer Details" },
        { key: "/dealers-purchase-invoice", label: "Purchase Invoice" },
        { key: "/dealers-purchase", label: "Purchase" },
        { key: "/dealers-approved-list", label: "Dealer Approved List" },
        { key: "/dealers-transaction", label: "Dealer Transaction" },
      ],
    },
    {
      key: "hr",
      icon: <TeamOutlined />,
      label: "HR",
      children: [
        { key: "/employees", label: "Employee Details" },
      ],
    },
  ];

  const [navSearch, setNavSearch] = useState("");
  const searchIndex = useMemo(() => flattenMenu(menuItems as MenuNode[]), [menuItems]);
  const searchOptions = useMemo(() => {
    const q = navSearch.trim().toLowerCase();
    if (!q) return [];
    return searchIndex
      .filter((i) => i.label.toLowerCase().includes(q) || i.trail.toLowerCase().includes(q))
      .slice(0, 12)
      .map((i) => ({
        value: i.path,
        label: (
          <div style={{ display: "flex", flexDirection: "column", lineHeight: 1.25 }}>
            <span style={{ fontWeight: 600 }}>{i.label}</span>
            {i.trail && <span style={{ fontSize: 11, color: "#94a3b8" }}>{i.trail}</span>}
          </div>
        ),
      }));
  }, [navSearch, searchIndex]);

  function goToSearch(path: string) {
    setNavSearch("");
    navigate(path);
  }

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
      <Sider
        collapsible
        collapsed={collapsed}
        trigger={null}
        width={230}
        style={{ position: "sticky", top: 0, height: "100vh" }}
      >
        <div
          style={{
            height: 60,
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: collapsed ? "0 20px" : "0 22px",
            color: "#fff",
          }}
        >
          <div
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
          </div>
          {!collapsed && (
            <span style={{ fontSize: 20, fontWeight: 700, letterSpacing: 0.5 }}>
              Silvix
            </span>
          )}
        </div>
        {!collapsed && (
          <div style={{ padding: "6px 12px 10px" }}>
            <AutoComplete
              value={navSearch}
              options={searchOptions}
              onChange={setNavSearch}
              onSelect={(val) => goToSearch(String(val))}
              filterOption={false}
              style={{ width: "100%" }}
              popupMatchSelectWidth={206}
              notFoundContent={navSearch.trim() ? "No matches" : null}
              allowClear
            >
              <Input
                prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
                placeholder="Search here…"
                style={{ borderRadius: 20 }}
              />
            </AutoComplete>
          </div>
        )}
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[
            location.pathname.startsWith("/employees")
              ? "/employees"
              : location.pathname.startsWith("/customers")
                ? "/customers"
                : location.pathname.startsWith("/dealers-purchase") &&
                    !location.pathname.startsWith("/dealers-purchase-invoice")
                  ? "/dealers-purchase"
                  : location.pathname.startsWith("/dealers/") ||
                      location.pathname === "/dealers"
                    ? "/dealers"
                    : location.pathname.startsWith("/products/products/inventory")
                      ? "/products/products/inventory"
                      : location.pathname,
          ]}
          defaultOpenKeys={
            location.pathname.startsWith("/products/products")
              ? ["products", "products-items"]
              : location.pathname.startsWith("/products")
                ? ["products", "metadata"]
                : ["customer", "dealer", "hr"]
          }
          items={menuItems}
          onClick={(e) => {
            if (e.key.startsWith("/")) navigate(e.key);
          }}
          style={{
            borderInlineEnd: "none",
            height: collapsed ? "calc(100vh - 60px)" : "calc(100vh - 116px)",
            overflowY: "auto",
          }}
        />
      </Sider>

      <Layout>
        <Header
          style={{
            padding: "0 20px",
            background: colorBgContainer,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            borderBottom: `1px solid ${BRAND.border}`,
            position: "sticky",
            top: 0,
            zIndex: 10,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
            <span
              onClick={() => setCollapsed((c) => !c)}
              style={{ fontSize: 18, cursor: "pointer", color: "#64748b" }}
            >
              {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            </span>
            <Select
              value={branches?.[0]?.id}
              style={{ minWidth: 190 }}
              variant="filled"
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
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
            <LiveRateWidget />
            <Dropdown menu={userMenu} trigger={["click"]} placement="bottomRight">
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  cursor: "pointer",
                }}
              >
                <Avatar
                  style={{ background: BRAND.primary }}
                  icon={<UserOutlined />}
                />
                <Typography.Text strong>
                  {user?.full_name || user?.username}
                </Typography.Text>
              </div>
            </Dropdown>
          </div>
        </Header>

        <Content style={{ margin: 24 }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
