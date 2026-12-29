/** The HSN code of silver that goes to a dealer: 7106 or 7112, with the descriptions of Settings → GST → codes and rates. */
import { Select } from "antd";
import { useRegisterState } from "./api";
import { silverCodeOptions } from "./gstRules";

export function SilverCodeSelect({ on, value, saved, onChange }: {
  /** The day of the entry; ``saved``: the code of the saved Metal Invoice; ``value``: what the user picked, null = nothing yet. */
  on: string; value: string | null; saved?: string; onChange: (code: string) => void;
}) {
  const state = useRegisterState(on).data;
  const options = silverCodeOptions(state?.silver_codes);
  const shown = value ?? (saved || state?.silver_code || undefined);
  return (
    <label style={{ display: "block", maxWidth: 420 }}>
      <span style={{ display: "block", fontSize: 12, color: "#64748b", marginBottom: 4 }}>HSN code of this silver</span>
      <Select aria-label="HSN code of this silver" style={{ width: "100%" }} placeholder="Choose 7106 or 7112" options={options}
        value={options.some((o) => o.value === shown) ? shown : undefined} onChange={onChange} />
    </label>
  );
}
