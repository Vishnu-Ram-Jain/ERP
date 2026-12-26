/** The Accountant pack as one Excel file: a sheet for every part the server sent. */
import { toCell } from "../../core/listExport.ts";
import { buildWorkbook, type CellKind } from "../../core/xlsx.ts";

export interface PackSheet { name: string; columns: [string, string][]; rows: (string | number | null)[][] }
export interface Pack { period: string; status: string; heading: string[]; sheets: PackSheet[] }

export function packWorkbook(pack: Pack): Uint8Array {
  return buildWorkbook(pack.sheets.map((s) => ({
    sheetName: s.name, heading: pack.heading, columns: s.columns.map(([title, kind]) => ({ title, kind: kind as CellKind })),
    rows: s.rows.map((r) => r.map((v, i) => toCell(s.columns[i][1] as CellKind, v))),
  })));
}
