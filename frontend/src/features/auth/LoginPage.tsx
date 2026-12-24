import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Button, Form, Input, Typography, message } from "antd";
import { LockOutlined, UserOutlined } from "@ant-design/icons";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { safeInternalPath } from "@/core/safeNavigation";
import { BRAND } from "@/theme";
import { APP_NAME, APP_TAGLINE, BrandLogo } from "@/components/BrandLogo";

export function LoginPage() {
  const { login, user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [loading, setLoading] = useState(false);

  // The page to return to comes from the address bar: only a path of this app is followed (ERP-DEV-016).
  const from = safeInternalPath((location.state as { from?: { pathname?: unknown } } | null)?.from?.pathname);

  if (user) {
    navigate(from, { replace: true });
  }

  async function onFinish(values: { username: string; password: string }) {
    setLoading(true);
    try {
      await login(values.username.trim(), values.password);
      message.success("Welcome back!");
      navigate(from, { replace: true });
    } catch (err) {
      message.error(errorMessage(err, "Login failed"));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="silvix-login">
      {/* Brand panel (owner 2026-12-24): the logo, the name in Cinzel and the tagline, centred in the green half; on a
          phone it sits above the sign-in form (index.css). */}
      <div
        className="silvix-brand-panel"
        style={{ background: `linear-gradient(160deg, ${BRAND.sidebarBg} 0%, ${BRAND.primaryDark} 100%)`, color: "#fff" }}
      >
        <div className="silvix-login-logo">
          <BrandLogo size={160} radius={32} tileColor={BRAND.primary} letterColor="#fff" />
        </div>
        <Typography.Title className="silvix-login-name" style={{ color: "#fff" }}>
          {APP_NAME}
        </Typography.Title>
        <Typography.Paragraph className="silvix-login-tagline" style={{ color: "rgba(255,255,255,0.8)" }}>
          {APP_TAGLINE}
        </Typography.Paragraph>
      </div>

      {/* Form panel */}
      <div className="silvix-login-form">
        <div style={{ width: "100%", maxWidth: 360 }}>
          <Typography.Title level={3} style={{ marginBottom: 4 }}>
            Sign in
          </Typography.Title>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 28 }}>
            Enter your credentials to continue.
          </Typography.Paragraph>

          <Form layout="vertical" onFinish={onFinish} requiredMark={false} size="large">
            <Form.Item
              name="username"
              label="Username"
              rules={[{ required: true, message: "Please enter your username" }]}
            >
              <Input prefix={<UserOutlined />} placeholder="username" autoFocus />
            </Form.Item>
            <Form.Item
              name="password"
              label="Password"
              rules={[{ required: true, message: "Please enter your password" }]}
            >
              <Input.Password prefix={<LockOutlined />} placeholder="••••••••" />
            </Form.Item>
            <Form.Item style={{ marginTop: 8 }}>
              <Button type="primary" htmlType="submit" block loading={loading}>
                Sign in
              </Button>
            </Form.Item>
          </Form>
        </div>
      </div>
    </div>
  );
}
