import { Spin } from "antd";

/** Shown while a page's code loads for the first time (route-level code splitting). */
export function PageLoading() {
  return (
    <div style={{ display: "flex", justifyContent: "center", padding: 48 }}>
      <Spin />
    </div>
  );
}
