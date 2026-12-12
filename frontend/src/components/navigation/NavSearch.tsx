import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AutoComplete, Input } from "antd";
import { SearchOutlined } from "@ant-design/icons";
import type { FlatLeaf } from "./navConfig";

interface Props {
  /** The destinations this user can see (from the shared navigation config). */
  leaves: FlatLeaf[];
  width?: number | string;
  onNavigate?: () => void;
}

/**
 * Jump to a menu page by name. This searches MENU ENTRIES only (page names and their
 * module/group), not customer, dealer, purchase or inventory records.
 */
export function NavSearch({ leaves, width = "100%", onNavigate }: Props) {
  const navigate = useNavigate();
  const [text, setText] = useState("");

  const options = useMemo(() => {
    const q = text.trim().toLowerCase();
    if (!q) return [];
    return leaves
      .filter((i) => i.label.toLowerCase().includes(q) || i.trail.toLowerCase().includes(q))
      .slice(0, 12)
      .map((i) => ({
        value: i.path,
        label: (
          <div style={{ display: "flex", flexDirection: "column", lineHeight: 1.25 }}>
            <span style={{ fontWeight: 600 }}>
              {i.label}
              {i.soon && <span className="silvix-soon" style={{ marginLeft: 8 }}>Soon</span>}
            </span>
            {i.trail && <span style={{ fontSize: 11, color: "#94a3b8" }}>{i.trail}</span>}
          </div>
        ),
      }));
  }, [text, leaves]);

  return (
    <AutoComplete
      value={text}
      options={options}
      onChange={setText}
      onSelect={(path) => {
        setText("");
        navigate(String(path));
        onNavigate?.();
      }}
      filterOption={false}
      style={{ width }}
      popupMatchSelectWidth={false}
      notFoundContent={text.trim() ? "No menu page matches" : null}
      allowClear
    >
      <Input
        aria-label="Search menu pages"
        prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
        placeholder="Search menu…"
        style={{ borderRadius: 20 }}
      />
    </AutoComplete>
  );
}
