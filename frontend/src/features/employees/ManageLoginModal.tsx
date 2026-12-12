import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Checkbox,
  Divider,
  Form,
  Input,
  Modal,
  Select,
  Skeleton,
  Switch,
  Typography,
  message,
} from "antd";
import { errorMessage } from "@/core/api";
import {
  useCreateUser,
  usePermissions,
  useRoles,
  useUpdateUser,
  useUsers,
} from "@/features/access/api";
import type { EmployeeListRow } from "./api";

interface Props {
  employee: EmployeeListRow | null;
  open: boolean;
  onClose: () => void;
}

export function ManageLoginModal({ employee, open, onClose }: Props) {
  const [form] = Form.useForm();
  const { data: permissions } = usePermissions(open);
  const { data: roles } = useRoles(open);
  const { data: users, isLoading: usersLoading } = useUsers(open);
  const createUser = useCreateUser();
  const updateUser = useUpdateUser();

  const existing = useMemo(
    () => users?.find((u) => u.employee_id === employee?.id) ?? null,
    [users, employee],
  );

  const [roleId, setRoleId] = useState<number | undefined>();
  const selectedRole = roles?.find((r) => r.id === roleId);
  const isSuperuser = selectedRole?.is_superuser ?? false;

  useEffect(() => {
    if (!open) return;
    const employeeRole = roles?.find((r) => r.name === "Employee");
    if (existing) {
      setRoleId(existing.role.id);
      form.setFieldsValue({
        username: existing.username,
        full_name: existing.full_name,
        role_id: existing.role.id,
        is_active: existing.is_active,
        permission_codes: existing.permissions.filter((p) => p !== "*"),
        password: "",
      });
    } else {
      setRoleId(employeeRole?.id);
      form.setFieldsValue({
        username: "",
        full_name: employee?.name ?? "",
        role_id: employeeRole?.id,
        is_active: true,
        permission_codes: [],
        password: "",
      });
    }
  }, [open, existing, roles, employee, form]);

  const grouped = useMemo(() => {
    const map: Record<string, { code: string; description: string }[]> = {};
    for (const p of permissions ?? []) {
      (map[p.module] ??= []).push({ code: p.code, description: p.description });
    }
    return Object.entries(map);
  }, [permissions]);

  async function onOk() {
    try {
      const values = await form.validateFields();
      if (existing) {
        await updateUser.mutateAsync({
          id: existing.id,
          payload: {
            full_name: values.full_name,
            is_active: values.is_active,
            role_id: values.role_id,
            permission_codes: isSuperuser ? [] : values.permission_codes ?? [],
            password: values.password ? values.password : undefined,
          },
        });
        message.success("Login updated");
      } else {
        await createUser.mutateAsync({
          username: values.username,
          password: values.password,
          full_name: values.full_name,
          role_id: values.role_id,
          employee_id: employee?.id ?? null,
          permission_codes: isSuperuser ? [] : values.permission_codes ?? [],
        });
        message.success("Login created");
      }
      onClose();
    } catch (err) {
      if ((err as { errorFields?: unknown }).errorFields) return; // form validation
      message.error(errorMessage(err, "Could not save login"));
    }
  }

  return (
    <Modal
      title={
        existing
          ? `Manage login — ${employee?.name}`
          : `Create login — ${employee?.name}`
      }
      open={open}
      onCancel={onClose}
      onOk={onOk}
      okText={existing ? "Save" : "Create login"}
      confirmLoading={createUser.isPending || updateUser.isPending}
      width={620}
      destroyOnClose
    >
      {usersLoading ? (
        <Skeleton active />
      ) : (
        <Form form={form} layout="vertical">
          <Form.Item
            name="username"
            label="Username"
            rules={[{ required: true, min: 3, message: "At least 3 characters" }]}
          >
            <Input disabled={Boolean(existing)} autoComplete="off" />
          </Form.Item>
          <Form.Item name="full_name" label="Display name">
            <Input />
          </Form.Item>
          <Form.Item
            name="password"
            label={existing ? "New password (leave blank to keep)" : "Password"}
            rules={
              existing
                ? [{ min: 6, message: "At least 6 characters" }]
                : [{ required: true, min: 6, message: "At least 6 characters" }]
            }
          >
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Form.Item name="role_id" label="Role" rules={[{ required: true }]}>
            <Select
              options={(roles ?? []).map((r) => ({ value: r.id, label: r.name }))}
              onChange={(v) => setRoleId(v)}
            />
          </Form.Item>
          {existing && (
            <Form.Item name="is_active" label="Active" valuePropName="checked">
              <Switch />
            </Form.Item>
          )}

          <Divider>Module permissions</Divider>
          {isSuperuser ? (
            <Alert
              type="info"
              showIcon
              message="Admin role has full access to everything — individual permissions are not needed."
            />
          ) : (
            <Form.Item name="permission_codes">
              <Checkbox.Group style={{ width: "100%" }}>
                {grouped.map(([module, perms]) => (
                  <div key={module} style={{ marginBottom: 12 }}>
                    <Typography.Text strong style={{ textTransform: "capitalize" }}>
                      {module.replace("_", " ")}
                    </Typography.Text>
                    <div style={{ marginTop: 6 }}>
                      {perms.map((p) => (
                        <Checkbox key={p.code} value={p.code} style={{ display: "block", marginLeft: 0 }}>
                          {p.description}
                        </Checkbox>
                      ))}
                    </div>
                  </div>
                ))}
              </Checkbox.Group>
            </Form.Item>
          )}
        </Form>
      )}
    </Modal>
  );
}
