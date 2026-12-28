import type { ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Drawer, Menu } from "antd";
import type { MenuProps } from "antd";
import { BRAND } from "@/theme";
import type { ActiveNav, FlatLeaf, NavCounts, NavLeaf, NavModule } from "./navConfig";
import { NavSearch } from "./NavSearch";

interface Props {
  open: boolean;
  onClose: () => void;
  modules: NavModule[];
  leaves: FlatLeaf[];
  active: ActiveNav;
  counts?: NavCounts;
  /** The existing branch indicator, shown inside the drawer on small screens. */
  branch: ReactNode;
  brand: ReactNode;
}

const leafLabel = ({ label, soon, count }: Pick<NavLeaf, "label" | "soon" | "count">, counts?: NavCounts) => (
  <span className="silvix-drawer-leaf">
    <span>{label}</span>
    {count && Boolean(counts?.[count]) && <Badge count={counts![count]} size="small" title="To receive" />}
    {soon && <span className="silvix-soon">Soon</span>}
  </span>
);

/**
 * Below 992px: a left drawer (opened by the hamburger) with search, the branch
 * indicator and the same navigation tree as the desktop bar, as tap-to-expand groups.
 */
export function MobileNav({ open, onClose, modules, leaves, active, counts, branch, brand }: Props) {
  const navigate = useNavigate();

  const items: MenuProps["items"] = modules.map((m) => {
    if (m.path) return { key: m.path, icon: m.icon, label: leafLabel(m) };
    const groups = m.groups ?? [];
    const titled = groups.length > 1 || groups.some((g) => g.title);
    return {
      key: m.key,
      icon: m.icon,
      label: m.label,
      children: titled
        ? groups.map((g) => ({
            key: `${m.key}::${g.title}`,
            label: g.title,
            children: g.items.map((i) => ({ key: i.path, label: leafLabel(i, counts) })),
          }))
        : groups.flatMap((g) => g.items.map((i) => ({ key: i.path, label: leafLabel(i, counts) }))),
    };
  });

  // Open the active module (and its group) when the drawer opens.
  const activeModule = modules.find((m) => m.key === active.moduleKey);
  const activeGroup = activeModule?.groups?.find((g) => g.items.some((i) => i.path === active.path));
  const openKeys = activeModule && !activeModule.path
    ? [activeModule.key, ...(activeGroup?.title ? [`${activeModule.key}::${activeGroup.title}`] : [])]
    : [];

  return (
    <Drawer
      placement="left"
      width={300}
      open={open}
      onClose={onClose}
      title={brand}
      closable
      styles={{
        header: { background: BRAND.sidebarBg, borderBottom: "1px solid rgba(255,255,255,0.08)", color: "#fff" },
        body: { background: BRAND.sidebarBg, padding: "12px 4px" },
      }}
    >
      <div style={{ padding: "0 8px 10px", display: "flex", flexDirection: "column", gap: 10 }}>
        <NavSearch leaves={leaves} onNavigate={onClose} />
        {branch}
      </div>
      <Menu
        key={open ? `open-${active.path ?? ""}` : "closed"}
        theme="dark"
        mode="inline"
        items={items}
        selectedKeys={active.path ? [active.path] : []}
        defaultOpenKeys={openKeys}
        onClick={({ key }) => {
          if (key.startsWith("/")) {
            navigate(key);
            onClose();
          }
        }}
        style={{ borderInlineEnd: "none" }}
      />
    </Drawer>
  );
}
