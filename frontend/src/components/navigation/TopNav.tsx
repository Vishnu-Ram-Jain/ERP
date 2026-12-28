import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import { Badge, Dropdown } from "antd";
import { DownOutlined } from "@ant-design/icons";
import type { ActiveNav, NavCounts, NavModule } from "./navConfig";

interface Props {
  modules: NavModule[];
  active: ActiveNav;
  counts?: NavCounts;
}

const panelId = (key: string) => `silvix-nav-panel-${key}`;

function focusablesIn(key: string): HTMLAnchorElement[] {
  return Array.from(document.getElementById(panelId(key))?.querySelectorAll("a") ?? []);
}

/**
 * Desktop primary navigation (emerald row). Direct modules are links; the others open
 * a dropdown / mega-menu panel. Panels are rendered by AntD in a portal on <body>, so
 * no table or scroll container can clip them, and AntD keeps them inside the viewport.
 *
 * Exactly one panel can be open (a single ``openKey``). Hover opens, click toggles,
 * moving into the panel keeps it open, clicking outside / Escape / choosing an item
 * closes it. Keyboard: Enter, Space or ArrowDown on a module opens it and focuses its
 * first item; ArrowUp/ArrowDown move between items; Tab past the last item moves on to
 * the next module; Escape closes and returns focus to the module.
 */
export function TopNav({ modules, active, counts }: Props) {
  const [openKey, setOpenKey] = useState<string | null>(null);
  const triggers = useRef<Record<string, HTMLElement | null>>({});
  const location = useLocation();

  // Any navigation closes the menu.
  useEffect(() => setOpenKey(null), [location.pathname]);

  // Escape closes the open panel and returns focus to its module.
  useEffect(() => {
    if (!openKey) return undefined;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const key = openKey;
      setOpenKey(null);
      triggers.current[key]?.focus();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [openKey]);

  function openAndFocusFirst(key: string) {
    setOpenKey(key);
    // The panel mounts in a portal shortly after the state change.
    let tries = 0;
    const focusFirst = () => {
      const first = focusablesIn(key)[0];
      if (first) first.focus();
      else if (tries++ < 20) setTimeout(focusFirst, 16);
    };
    setTimeout(focusFirst, 0);
  }

  function focusModule(index: number) {
    const m = modules[index];
    if (m) triggers.current[m.key]?.focus();
  }

  function onTriggerKeyDown(e: ReactKeyboardEvent, key: string) {
    if (e.key === "Enter" || e.key === " " || e.key === "ArrowDown") {
      e.preventDefault(); // no synthetic click toggling it straight back
      if (openKey === key && e.key !== "ArrowDown") setOpenKey(null);
      else openAndFocusFirst(key);
    }
  }

  function onPanelKeyDown(e: ReactKeyboardEvent, key: string, index: number) {
    const items = focusablesIn(key);
    const at = items.indexOf(document.activeElement as HTMLAnchorElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = e.key === "ArrowDown" ? (at + 1) % items.length : (at - 1 + items.length) % items.length;
      items[next]?.focus();
    } else if (e.key === "Tab") {
      if (!e.shiftKey && at === items.length - 1) {
        e.preventDefault();
        setOpenKey(null);
        focusModule(index + 1);
      } else if (e.shiftKey && at === 0) {
        e.preventDefault();
        setOpenKey(null);
        triggers.current[key]?.focus();
      }
    }
  }

  return (
    <nav className="silvix-topnav" aria-label="Main navigation">
      <ul className="silvix-topnav-list">
        {modules.map((m, index) => {
          const isActive = active.moduleKey === m.key;
          const isOpen = openKey === m.key;
          const cls = `silvix-topnav-item${isActive ? " is-active" : ""}${isOpen ? " is-open" : ""}`;

          if (m.path) {
            return (
              <li key={m.key}>
                <Link
                  ref={(el) => { triggers.current[m.key] = el; }}
                  to={m.path}
                  className={cls}
                  aria-current={isActive ? "page" : undefined}
                  onMouseEnter={() => setOpenKey(null)}
                >
                  {m.icon}
                  <span>{m.label}</span>
                </Link>
              </li>
            );
          }

          const panel = (
            <div
              id={panelId(m.key)}
              className={`silvix-mega${m.mega ? " is-mega" : ""}`}
              role="menu"
              aria-label={m.label}
              onKeyDown={(e) => onPanelKeyDown(e, m.key, index)}
            >
              <div className="silvix-mega-groups">
                {(m.groups ?? []).map((g, gi) => (
                  <section key={g.title ?? gi} className="silvix-mega-group">
                    {g.title && <div className="silvix-mega-title">{g.title}</div>}
                    <ul className={g.twoColumns ? "is-two-col" : undefined}>
                      {g.items.map((it) => {
                        const here = active.path === it.path;
                        return (
                          <li key={it.path}>
                            <Link
                              role="menuitem"
                              to={it.path}
                              className={here ? "is-active" : undefined}
                              aria-current={here ? "page" : undefined}
                              onClick={() => setOpenKey(null)}
                            >
                              <span>{it.label}</span>
                              {it.count && Boolean(counts?.[it.count]) && <Badge count={counts![it.count]} size="small" title="To receive" />}
                              {it.soon && <span className="silvix-soon">Soon</span>}
                            </Link>
                          </li>
                        );
                      })}
                    </ul>
                  </section>
                ))}
              </div>
            </div>
          );

          return (
            <li key={m.key}>
              <Dropdown
                open={isOpen}
                onOpenChange={(open) =>
                  setOpenKey((cur) => (open ? m.key : cur === m.key ? null : cur))
                }
                trigger={["hover", "click"]}
                mouseEnterDelay={0.06}
                mouseLeaveDelay={0.15}
                placement="bottomLeft"
                autoAdjustOverflow
                // Slide the panel left when it would pass the window's right edge (the wide
                // Products panel at ~1000px widths) instead of overflowing the page.
                align={{ overflow: { adjustX: false, adjustY: false, shiftX: true } }}
                menu={{ items: [] }}
                dropdownRender={() => panel}
                // No AntD show/hide animation: a closed (or just-chosen) menu disappears at
                // once instead of waiting for an animation-end event while the next page
                // renders. The panel's own 150ms fade-in (index.css) only affects opening.
                transitionName=""
              >
                <button
                  ref={(el) => { triggers.current[m.key] = el; }}
                  type="button"
                  className={cls}
                  aria-haspopup="menu"
                  aria-expanded={isOpen}
                  aria-controls={isOpen ? panelId(m.key) : undefined}
                  onKeyDown={(e) => onTriggerKeyDown(e, m.key)}
                >
                  {m.icon}
                  <span>{m.label}</span>
                  <DownOutlined className="silvix-topnav-caret" />
                </button>
              </Dropdown>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
