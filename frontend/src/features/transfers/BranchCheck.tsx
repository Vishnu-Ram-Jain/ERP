import { useEffect, useState } from "react";
import { Alert, Button, Col, Modal, Row, Table } from "antd";
import { useSeveralBranches } from "@/components/BranchSelect";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useTransferCheck } from "./api";
import { checkedToday, g3 } from "./transferRules";

/** Admin: do the goods and the money of all branches add up to those of the shop, and to what was purchased? */
export function CheckBranches({ onClose }: { onClose: () => void }) {
  const { data, isFetching, error } = useTransferCheck(true);
  return (
    <Modal open title="Check all branches" footer={<Button onClick={onClose}>Close</Button>} onCancel={onClose} width={820} loading={isFetching}>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : data && (
        <>
          {data.problems.length === 0
            ? <Alert type="success" showIcon message="Everything adds up" description={`${data.transfers} transfers and ${data.lines} purchase lines were compared.`} />
            : <Table size="small" rowKey={(r) => `${r.check}${r.problem}${r.purchase_ref}${r.transfer_no}`} pagination={false} scroll={{ x: true, y: 400 }} dataSource={data.problems}
                columns={[{ title: "Check", dataIndex: "check" }, { title: "Transfer", dataIndex: "transfer_no" }, { title: "Purchase", dataIndex: "purchase_ref" },
                  { title: "What is wrong", dataIndex: "problem" }]} />}
          <Row gutter={[16, 16]} style={{ marginTop: 16 }}>
            <Col xs={24} md={12}>
              <Table size="small" rowKey="place" pagination={false} dataSource={data.goods} title={() => "Tagged pieces"}
                columns={[{ title: "Where", dataIndex: "place" }, { title: "Pieces", align: "right", dataIndex: "pieces" },
                  { title: "Gross Wt (g)", align: "right", render: (_, r) => g3(r.gross_wt) }]} />
            </Col>
            <Col xs={24} md={12}>
              <Table size="small" rowKey="mode" pagination={false} dataSource={data.money} title={() => "Money in less money out, since the start"}
                columns={[{ title: "Mode", dataIndex: "mode" }, { title: "All branches", align: "right", render: (_, r) => fmtMoney(r.branches) },
                  { title: "Shop", align: "right", render: (_, r) => fmtMoney(r.shop) }]} />
            </Col>
          </Row>
        </>
      )}
    </Modal>
  );
}

const KEY = "silvix_branches_checked";

/** On the dashboard, for those who may settle differences: the comparison runs once a day, and only a difference is shown. */
export function BranchCheckWarning() {
  const { can } = useAuth();
  const several = useSeveralBranches();
  const [open, setOpen] = useState(false);
  const [done] = useState(() => checkedToday(window.localStorage.getItem(KEY)));
  const { data } = useTransferCheck(several && !done && can("stock_transfer:settle"));
  useEffect(() => {
    if (data && !data.problems.length) window.localStorage.setItem(KEY, new Date().toDateString());
  }, [data]);
  if (!data?.problems.length) return null;
  return (
    <>
      <Alert type="error" showIcon style={{ marginBottom: 16 }} message="The branches do not add up to the shop"
        description={data.problems.slice(0, 3).map((p) => [p.transfer_no, p.problem].filter(Boolean).join(": ")).join(" ")}
        action={<Button size="small" onClick={() => setOpen(true)}>See all ({data.problems.length})</Button>} />
      {open && <CheckBranches onClose={() => setOpen(false)} />}
    </>
  );
}
