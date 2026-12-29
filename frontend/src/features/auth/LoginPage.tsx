import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Alert, Button, Form, Input, Typography, message } from "antd";
import axios from "axios";
import { LockOutlined, MobileOutlined, UserOutlined } from "@ant-design/icons";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { clock, digits } from "@/core/loginRules";
import { safeInternalPath } from "@/core/safeNavigation";
import { BRAND } from "@/theme";
import { APP_NAME, APP_TAGLINE, BrandLogo } from "@/components/BrandLogo";

export function LoginPage() {
  const { login, enterCode, user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [loading, setLoading] = useState(false);
  const [ticket, setTicket] = useState("");
  const [recovery, setRecovery] = useState(false);
  const [wait, setWait] = useState(0);
  useEffect(() => {
    if (!wait) return;
    const t = setTimeout(() => setWait(wait - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  // The page to return to comes from the address bar: only a path of this app is followed (ERP-DEV-016).
  const from = safeInternalPath((location.state as { from?: { pathname?: unknown } } | null)?.from?.pathname);

  if (user) {
    navigate(from, { replace: true });
  }

  async function run(work: () => Promise<string | void>) {
    setLoading(true);
    try {
      const next = await work();
      if (next) {
        setTicket(next);
        return;
      }
      message.success("Welcome back!");
      navigate(from, { replace: true });
    } catch (err) {
      const answer = axios.isAxiosError(err) ? err.response : undefined;
      const data = answer?.data as { code?: string; detail?: string; details?: { seconds?: number } } | undefined;
      if (data?.code === "login_wait") setWait(data.details?.seconds ?? 30);
      else message.error(errorMessage(err, "Login failed"));
      if (data?.detail === "Please enter your password again") setTicket("");
    } finally {
      setLoading(false);
    }
  }
  const button = (text: string) => (
    <Form.Item style={{ marginTop: 8 }}>
      <Button type="primary" htmlType="submit" block loading={loading} disabled={wait > 0}>{wait ? `Wait ${clock(wait)}` : text}</Button>
    </Form.Item>
  );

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
            {ticket ? "Second step" : "Sign in"}
          </Typography.Title>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 28 }}>
            {!ticket ? "Enter your credentials to continue." : recovery ? "Enter one of your printed recovery codes." : "Enter the 6 digits your phone app shows now."}
          </Typography.Paragraph>
          {wait > 0 && <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="Too many tries. Please wait." />}

          {ticket && (
            <Form key={ticket + String(recovery)} layout="vertical" requiredMark={false} size="large"
              onFinish={(v: { code: string }) => run(() => enterCode(ticket, recovery ? v.code : digits(v.code), recovery))}>
              <Form.Item name="code" label={recovery ? "Recovery code" : "Code"}
                rules={[{ required: true, message: "Please enter the code" }, { min: 6, message: "At least 6 characters" }]}>
                <Input prefix={<MobileOutlined />} inputMode={recovery ? "text" : "numeric"} autoComplete="one-time-code" maxLength={recovery ? 20 : 7} autoFocus />
              </Form.Item>
              {button("Continue")}
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <Button type="link" style={{ padding: 0 }} onClick={() => { setTicket(""); setRecovery(false); }}>Back</Button>
                <Button type="link" style={{ padding: 0 }} onClick={() => setRecovery(!recovery)}>{recovery ? "Use the phone" : "Phone not at hand?"}</Button>
              </div>
            </Form>
          )}
          {!ticket && <Form layout="vertical" onFinish={(v: { username: string; password: string }) => run(() => login(v.username.trim(), v.password))} requiredMark={false} size="large">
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
            {button("Sign in")}
          </Form>}
        </div>
      </div>
    </div>
  );
}
