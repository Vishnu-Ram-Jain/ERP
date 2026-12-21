import { App, Button } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import { useAuth } from "@/core/auth";
import { openTagPrintPreview } from "./openPreview.ts";
import { printQuestion } from "./printFlow.ts";

/**
 * The question asked as soon as pieces are tagged (owner, 2026-12-21), the same on every tagging
 * screen: "6 items are tagged. Do you want to print these 6 tags?". Print opens the Tag Print
 * Preview with all of them; nothing is sent to the printer from here. Users who may not print
 * tags are not asked.
 */
export function useAskToPrint() {
  const { modal } = App.useApp();
  const { can } = useAuth();
  return (created: readonly { id: number; tag_number: string }[], from: string): void => {
    if (!created.length || !can("tag_print:print", "tag_print:reprint")) return;
    const q = printQuestion(created.map((c) => c.id));
    const box = modal.confirm({
      title: q.title,
      icon: <PrinterOutlined />,
      width: 520,
      content: (
        <>
          <p>{q.question}</p>
          <div style={{ maxHeight: 160, overflowY: "auto" }}>{created.map((c) => c.tag_number).join(", ")}</div>
        </>
      ),
      footer: (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, justifyContent: "flex-end", marginTop: 16 }}>
          <Button onClick={() => box.destroy()}>{q.groups.length > 1 ? "Close" : "Not now"}</Button>
          {q.groups.map((g) => (
            <Button key={g.label} type="primary" icon={<PrinterOutlined />} onClick={() => {
              openTagPrintPreview(g.ids, from);
              if (q.groups.length === 1) box.destroy();      // several groups: stay open for the next one
            }}>{g.label}</Button>
          ))}
        </div>
      ),
    });
  };
}
