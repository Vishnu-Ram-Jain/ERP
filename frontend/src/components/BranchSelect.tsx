import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { App, Select } from "antd";
import { ShopOutlined } from "@ant-design/icons";
import { hashKey, useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import { useAuth } from "@/core/auth";
import {
  ALL, canShowTogether, chooseBranch, chosenBranch, isEntryPage, pageAfterChange, showTogether, startBranch, type Branch,
} from "@/core/branch";
import { BRAND } from "@/theme";

/** The branches this person may use. */
export function useMyBranches() {
  return useQuery({
    queryKey: ["branches"],
    queryKeyHashFn: hashKey,
    queryFn: async () => (await api.get<Branch[]>("/branches")).data,
    staleTime: 5 * 60_000,
  });
}

/** The branch this person works in now. */
export function useHere() {
  return startBranch(useMyBranches().data ?? [], chosenBranch())?.id;
}

/** Whether the shop has more than one branch, also when this person has only one of them. */
export function useSeveralBranches() {
  return useMyBranches().data?.some((b) => b.several) ?? false;
}

/**
 * The branch of this tab. ``scope`` changes with it, so the page below starts again with the figures of the new branch.
 * "All branches" is kept only for the dashboard and the reports; every other page is always in one branch.
 */
export function useBranchChoice(listPath: string | undefined) {
  const { can } = useAuth();
  const { modal } = App.useApp();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const { data: branches } = useMyBranches();
  const [id, setId] = useState(chosenBranch);
  const [all, setAll] = useState(false);

  const several = (branches?.length ?? 0) > 1;
  const current = startBranch(branches ?? [], id);
  const mayAll = several && canShowTogether(pathname) && can("report:all_branches");
  const together = all && mayAll;
  showTogether(together);                          // before the page below asks for its figures

  useEffect(() => {
    if (several && current && current.id !== id) {
      chooseBranch(current.id);
      setId(current.id);
    }
  }, [several, current, id]);

  function change(value: number | typeof ALL) {
    const apply = () => {
      if (value === ALL) return setAll(true);
      chooseBranch(value);
      setAll(false);
      setId(value);
      const next = pageAfterChange(pathname, listPath);
      if (next !== pathname) navigate(next);
    };
    if (!isEntryPage(pathname)) return apply();
    modal.confirm({
      title: "Change the branch?",
      content: "What is typed on this page and not saved will be lost.",
      okText: "Change branch",
      cancelText: "Stay here",
      onOk: apply,
    });
  }

  return { branches: branches ?? [], several, current, together, mayAll, change, scope: together ? ALL : several ? String(id ?? "") : "" };
}

const STATUS: Partial<Record<Branch["status"], string>> = { paused: " (paused)", closed: " (closed)" };

export function BranchSelect({ choice, isDesktop }: { choice: ReturnType<typeof useBranchChoice>; isDesktop: boolean }) {
  const { branches, several, current, together, mayAll, change } = choice;
  const icon = <ShopOutlined style={{ marginRight: 8, color: isDesktop ? BRAND.primary : undefined }} />;
  if (!several) {
    return current ? <span aria-label="Branch" style={{ whiteSpace: "nowrap", color: isDesktop ? undefined : "#fff" }}>{icon}{current.name}</span> : null;
  }
  return (
    <Select<number | typeof ALL>
      value={together ? ALL : current?.id}
      onChange={change}
      style={{ minWidth: 190, width: isDesktop ? undefined : "100%" }}
      // Filled (light grey) in the white header; outlined (white) on the dark drawer.
      variant={isDesktop ? "filled" : "outlined"}
      aria-label="Branch"
      options={[
        ...(mayAll ? [{ value: ALL as typeof ALL, label: <span>{icon}All branches</span> }] : []),
        ...branches.map((b) => ({ value: b.id, label: <span>{icon}{b.name}{STATUS[b.status]}</span> })),
      ]}
    />
  );
}
