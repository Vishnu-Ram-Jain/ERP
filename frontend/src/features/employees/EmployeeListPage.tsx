import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Dropdown, Space, Switch, Tag, Typography } from "antd";
import {
  DeleteOutlined,
  EditOutlined,
  EyeOutlined,
  KeyOutlined,
  PlusOutlined,
  StopOutlined,
  CheckCircleOutlined,
  MoreOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn, type QueryState } from "@/components/DataTable";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import {
  useDeleteEmployee,
  useEmployees,
  useSetActive,
  type EmployeeListRow,
} from "./api";
import { ManageLoginModal } from "./ManageLoginModal";

export function EmployeeListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const [query, setQuery] = useState<QueryState>({ page: 1, pageSize: 50 });
  const [search, setSearch] = useState("");
  const [active, setActive] = useState(true);
  const [loginFor, setLoginFor] = useState<EmployeeListRow | null>(null);

  const { modal, message } = App.useApp();
  const { data, isLoading } = useEmployees({
    ...query,
    search,
    active,
  });
  const setActiveMut = useSetActive();
  const del = useDeleteEmployee();

  const canManage = can("employee:update");

  async function toggleActive(row: EmployeeListRow) {
    try {
      await setActiveMut.mutateAsync({ id: row.id, is_active: !row.is_active });
      message.success(row.is_active ? "Employee deactivated" : "Employee activated");
    } catch (err) {
      message.error(errorMessage(err));
    }
  }

  function confirmDelete(row: EmployeeListRow) {
    modal.confirm({
      title: `Delete ${row.name}?`,
      content: "The employee will be removed from active lists. Recoverable by an admin.",
      okText: "Delete",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await del.mutateAsync(row.id);
          message.success("Employee deleted");
        } catch (err) {
          message.error(errorMessage(err));
        }
      },
    });
  }

  const columns: DataColumn<EmployeeListRow>[] = [
    {
      key: "sno",
      title: "S.No",
      alwaysVisible: true,
      width: 70,
      render: (_row, i) => (query.page - 1) * query.pageSize + i + 1,
    },
    {
      key: "action",
      title: "Action",
      alwaysVisible: true,
      width: 80,
      render: (row) => {
        const items = [
          {
            key: "view",
            icon: <EyeOutlined />,
            label: "View Profile",
            onClick: () => navigate(`/employees/${row.id}`),
          },
          ...(canManage
            ? [
                {
                  key: "edit",
                  icon: <EditOutlined />,
                  label: "Edit",
                  onClick: () => navigate(`/employees/${row.id}/edit`),
                },
              ]
            : []),
          ...(can("user:manage")
            ? [
                {
                  key: "login",
                  icon: <KeyOutlined />,
                  label: "Manage Login",
                  onClick: () => setLoginFor(row),
                },
              ]
            : []),
          ...(canManage
            ? [
                {
                  key: "active",
                  icon: row.is_active ? <StopOutlined /> : <CheckCircleOutlined />,
                  label: row.is_active ? "Deactivate" : "Activate",
                  onClick: () => toggleActive(row),
                },
              ]
            : []),
          ...(can("employee:delete")
            ? [
                { type: "divider" as const },
                {
                  key: "delete",
                  icon: <DeleteOutlined />,
                  label: "Delete",
                  danger: true,
                  onClick: () => confirmDelete(row),
                },
              ]
            : []),
        ];
        return (
          <Dropdown menu={{ items }} trigger={["click"]}>
            <Button size="small" type="primary" ghost icon={<MoreOutlined />} />
          </Dropdown>
        );
      },
    },
    {
      key: "name",
      title: "Name",
      sorter: true,
      render: (row) => <Link to={`/employees/${row.id}`}>{row.name}</Link>,
      exportValue: (row) => row.name,
    },
    { key: "mobile", title: "Mobile", dataIndex: "contact_number", sorter: true },
    { key: "code", title: "Employee Code", dataIndex: "code", sorter: true },
    {
      key: "branch",
      title: "Branch",
      render: (row) => row.branch?.name ?? "—",
      exportValue: (row) => row.branch?.name ?? "",
    },
    {
      key: "address",
      title: "Address",
      dataIndex: "address1",
      width: 240,
    },
    {
      key: "designation",
      title: "Designation",
      render: (row) => (row.designation ? <Tag>{row.designation.label}</Tag> : "—"),
      exportValue: (row) => row.designation?.label ?? "",
    },
    {
      key: "doj",
      title: "DOJ",
      sorter: true,
      render: (row) => (row.doj ? dayjs(row.doj).format("DD-MM-YYYY") : "—"),
      exportValue: (row) => (row.doj ? dayjs(row.doj).format("DD-MM-YYYY") : ""),
    },
  ];

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Typography.Title level={3} style={{ marginBottom: 0 }}>
          {active ? "Active" : "Inactive"} Employee Details
        </Typography.Title>
      </div>

      <DataTable<EmployeeListRow>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isLoading}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={search}
        onSearchChange={(s) => {
          setSearch(s);
          setQuery((q) => ({ ...q, page: 1 }));
        }}
        searchPlaceholder="Search name, code, mobile…"
        exportName="employees"
        leftToolbar={
          <Space>
            <span style={{ color: "#64748b" }}>Active Employees</span>
            <Switch
              checked={active}
              onChange={(v) => {
                setActive(v);
                setQuery((q) => ({ ...q, page: 1 }));
              }}
            />
          </Space>
        }
        rightToolbar={
          can("employee:create") && (
            <GoldButton
              icon={<PlusOutlined />}
              onClick={() => navigate("/employees/new")}
            >
              Add Employee Details
            </GoldButton>
          )
        }
      />

      <ManageLoginModal
        employee={loginFor}
        open={Boolean(loginFor)}
        onClose={() => setLoginFor(null)}
      />
    </div>
  );
}
