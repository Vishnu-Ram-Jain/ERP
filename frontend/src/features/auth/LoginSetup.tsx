import { Button, Card, Space, Typography } from "antd";
import { useAuth } from "@/core/auth";
import { useMyLogin } from "./api";
import { PasswordForm, SecondStepSetup } from "./parts";

/** Shown instead of the ERP until the person has a password of their own and, where it is compulsory, the second step. */
export function LoginSetup() {
  const { user, reload, logout } = useAuth();
  const { data } = useMyLogin();
  const password = user?.setup === "password";
  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 16 }}>
      <Card style={{ width: "100%", maxWidth: 480 }} title={password ? "Choose a new password" : "Set up the second step"}
        extra={<Button type="link" onClick={() => void logout()}>Log out</Button>}>
        <Space direction="vertical" style={{ width: "100%" }}>
          <Typography.Text type="secondary">
            {password ? "This password was made for you, or it is too short. Choose your own." : "Your role needs a code from your phone at every login, after the password."}
          </Typography.Text>
          {password
            ? data && <PasswordForm code={data.second_step} shortest={data.shortest_password} onDone={() => undefined} />
            : <SecondStepSetup hasOne={false} onDone={() => void reload()} />}
        </Space>
      </Card>
    </div>
  );
}
