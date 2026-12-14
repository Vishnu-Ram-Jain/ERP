import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { App as AntApp, ConfigProvider } from "antd";
import App from "./App";
import { AuthProvider } from "@/core/auth";
import { queryClient } from "@/core/queryClient";
import { routablePath } from "@/core/safeNavigation";
import { theme } from "./theme";
import "./index.css";

// Before the router first matches the address (ERP-DEV-016): see routablePath.
const fixedPath = routablePath(window.location.pathname);
if (fixedPath !== null) {
  window.history.replaceState(window.history.state, "", fixedPath + window.location.search + window.location.hash);
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ConfigProvider theme={theme}>
      <AntApp>
        <QueryClientProvider client={queryClient}>
          <BrowserRouter>
            <AuthProvider>
              <App />
            </AuthProvider>
          </BrowserRouter>
        </QueryClientProvider>
      </AntApp>
    </ConfigProvider>
  </React.StrictMode>,
);
