import { Button } from "antd";
import type { ReactNode } from "react";
import { ArrowLeftOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { navHistory } from "@/core/navHistory";

/**
 * Go back to the ERP screen the user came from (its list filters and page come back with it,
 * ERP-DEV-012), or to `fallback` (the module's list) when the screen was opened directly.
 * Never leaves the ERP for unrelated browser history (core/navHistory.ts).
 */
export function useGoBack(fallback: string) {
  const navigate = useNavigate();
  return () => {
    const steps = navHistory.steps();
    if (steps === null) navigate(fallback);
    else navigate(steps);
  };
}

/** The shared Back button (owner 2026-12-22). */
export function BackButton({ fallback, children = "Back", icon = <ArrowLeftOutlined /> }: {
  fallback: string;
  children?: ReactNode;
  icon?: ReactNode;
}) {
  const goBack = useGoBack(fallback);
  return <Button icon={icon} onClick={goBack}>{children}</Button>;
}
