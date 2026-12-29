/**
 * Minimal, dependency-light .xlsx writer (ERP-DEV-015) for list downloads.
 *
 * A genuine Office Open XML workbook (one sheet, or several for a report pack) zipped with `fflate` (MIT, no dependencies;
 * the only library this feature adds). It writes exactly what the list downloads need:
 *   - typed cells: numbers (money 2 dp, weights 3 dp, integers), real dates, and text cells
 *     (receipt numbers, tags, contact numbers and codes stay text, so leading zeros are kept);
 *   - a bold, shaded header row that stays frozen, column widths, an AutoFilter, a sheet name;
 *   - all Unicode text (XML-escaped; characters XML cannot hold are dropped);
 *   - formula-injection prevention: a cell is never a formula. Every text value is an inline
 *     string, and text that a spreadsheet would read as a formula when typed or re-imported
 *     (starting with = + - @, tab or carriage return) is also marked "quote prefix", so Excel
 *     keeps it as text even when the cell is edited.
 * Nothing here reads files, so the library's unzip code is never used.
 */
import { strToU8, zipSync } from "fflate";

export type CellKind = "text" | "money" | "weight" | "int" | "number" | "date" | "datetime";
export type CellValue = string | number | Date | null | undefined;

export interface SheetColumn {
  title: string;
  kind: CellKind;
  /** Character width; estimated from the content when left out. */
  width?: number;
}

export interface SheetSpec {
  sheetName: string;
  columns: SheetColumn[];
  rows: CellValue[][];
  /** Lines above the column titles (a GST month, its status and the time). */
  heading?: string[];
}

/** Excel's limit for one cell's text. */
export const MAX_CELL_TEXT = 32767;
/** Text a spreadsheet may treat as a formula. */
export const FORMULA_START = /^[=+\-@\t\r]/;

// Style ids (cellXfs order in styles.xml below).
const S = { header: 1, money: 2, weight: 3, int: 4, date: 5, datetime: 6, text: 7, textQuoted: 8, number: 0 } as const;

// eslint-disable-next-line no-control-regex
const XML_INVALID = /[\u0000-\u0008\u000B\u000C\u000E-\u001F￾￿]/g;

export function xmlEscape(s: string): string {
  return s.replace(XML_INVALID, "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** 0 -> "A", 25 -> "Z", 26 -> "AA". */
export function columnName(index: number): string {
  let n = index + 1;
  let out = "";
  while (n > 0) {
    const m = (n - 1) % 26;
    out = String.fromCharCode(65 + m) + out;
    n = Math.floor((n - 1) / 26);
  }
  return out;
}

/** A valid sheet name: no [ ] : * ? / \, not starting or ending with ', at most 31 characters. */
export function safeSheetName(name: string): string {
  const cleaned = name.replace(/[[\]:*?/\\]/g, " ").replace(/^'+|'+$/g, "").trim().slice(0, 31).trim();
  return cleaned || "Sheet1";
}

/** Excel date serial of the calendar date / wall-clock time shown (1900 date system). */
export function excelSerial(d: Date): number {
  const utc = Date.UTC(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds());
  return utc / 86_400_000 + 25_569;   // 25569 = days from 1899-12-30 to 1970-01-01
}

function isNumberKind(kind: CellKind) {
  return kind === "money" || kind === "weight" || kind === "int" || kind === "number";
}

function textCell(ref: string, value: string): string {
  const v = value.length > MAX_CELL_TEXT ? value.slice(0, MAX_CELL_TEXT) : value;
  const style = FORMULA_START.test(v) ? S.textQuoted : S.text;
  return `<c r="${ref}" s="${style}" t="inlineStr"><is><t xml:space="preserve">${xmlEscape(v)}</t></is></c>`;
}

/** One cell's XML ("" for an empty cell). A value that does not fit its column's kind is written as text. */
export function cellXml(ref: string, kind: CellKind, value: CellValue): string {
  if (value === null || value === undefined || value === "") return "";
  if (isNumberKind(kind)) {
    const n = typeof value === "number" ? value : Number(value);
    if (typeof value !== "object" && Number.isFinite(n) && String(value).trim() !== "") {
      const style = kind === "money" ? S.money : kind === "weight" ? S.weight : kind === "int" ? S.int : S.number;
      return `<c r="${ref}" s="${style}"><v>${n}</v></c>`;
    }
    return textCell(ref, String(value));
  }
  if (kind === "date" || kind === "datetime") {
    const d = value instanceof Date ? value : null;
    if (d && !Number.isNaN(d.getTime())) {
      const serial = kind === "date" ? Math.floor(excelSerial(d)) : excelSerial(d);
      return `<c r="${ref}" s="${kind === "date" ? S.date : S.datetime}"><v>${serial}</v></c>`;
    }
    return textCell(ref, String(value));
  }
  return textCell(ref, value instanceof Date ? value.toISOString() : String(value));
}

function estimateWidth(col: SheetColumn, rows: CellValue[][], index: number): number {
  if (col.width) return col.width;
  const base = col.kind === "date" ? 12 : col.kind === "datetime" ? 17 : 8;
  let longest = col.title.length;
  for (let r = 0; r < rows.length && r < 500; r++) {
    const v = rows[r][index];
    if (v === null || v === undefined || v instanceof Date) continue;
    const len = typeof v === "number" ? v.toFixed(col.kind === "weight" ? 3 : 2).length + 2 : String(v).length;
    if (len > longest) longest = len;
  }
  return Math.min(60, Math.max(base, longest + 2));
}

const STYLES = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="3"><numFmt numFmtId="164" formatCode="0.000"/><numFmt numFmtId="165" formatCode="dd\\-mm\\-yyyy"/><numFmt numFmtId="166" formatCode="dd\\-mm\\-yyyy\\ hh:mm"/></numFmts>
<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font><font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFE6F4EF"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="9">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="49" fontId="1" fillId="2" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1" applyFill="1"/>
<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="1" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" quotePrefix="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>`;

const MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
const REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";

/** The worksheet XML (exported for tests). */
export function sheetXml(spec: SheetSpec): string {
  const { columns, rows } = spec;
  const lastCol = columnName(Math.max(columns.length, 1) - 1);
  const heading = spec.heading ?? [];
  const top = heading.length ? heading.length + 2 : 1;      // the row of the column titles
  const lastRow = rows.length + top;
  const cols = columns.map((c, i) =>
    `<col min="${i + 1}" max="${i + 1}" width="${estimateWidth(c, rows, i)}" customWidth="1"/>`).join("");
  const above = heading.map((t, i) => `<row r="${i + 1}">${textCell(`A${i + 1}`, t)}</row>`).join("");
  const header = `<row r="${top}">${columns.map((c, i) =>
    `<c r="${columnName(i)}${top}" s="${S.header}" t="inlineStr"><is><t xml:space="preserve">${xmlEscape(c.title)}</t></is></c>`).join("")}</row>`;
  const names = columns.map((_c, i) => columnName(i));
  const body: string[] = new Array(rows.length);
  for (let r = 0; r < rows.length; r++) {
    const n = r + top + 1;
    const row = rows[r];
    let cells = "";
    for (let i = 0; i < columns.length; i++) cells += cellXml(`${names[i]}${n}`, columns[i].kind, row[i]);
    body[r] = `<row r="${n}">${cells}</row>`;
  }
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="${MAIN_NS}" xmlns:r="${REL_NS}"><dimension ref="A1:${lastCol}${lastRow}"/>`
    + `<sheetViews><sheetView workbookViewId="0"><pane ySplit="${top}" topLeftCell="A${top + 1}" activePane="bottomLeft" state="frozen"/>`
    + `<selection pane="bottomLeft" activeCell="A${top + 1}" sqref="A${top + 1}"/></sheetView></sheetViews>`
    + `<sheetFormatPr defaultRowHeight="15"/>${cols ? `<cols>${cols}</cols>` : ""}`
    + `<sheetData>${above}${header}${body.join("")}</sheetData>`
    + (columns.length ? `<autoFilter ref="A${top}:${lastCol}${lastRow}"/>` : "")
    + `</worksheet>`;
}

/** The complete .xlsx file with one sheet. */
export const buildXlsx = (spec: SheetSpec): Uint8Array => buildWorkbook([spec]);

/** The complete .xlsx file; the sheets' names must differ. */
export function buildWorkbook(specs: SheetSpec[]): Uint8Array {
  const names = specs.map((s) => safeSheetName(s.sheetName));
  const filters = specs.map((spec, i) => {
    if (!spec.columns.length) return "";
    const lastCol = columnName(spec.columns.length - 1);
    const top = spec.heading?.length ? spec.heading.length + 2 : 1;
    const quoted = `'${names[i].replace(/'/g, "''")}'`;
    return `<definedName name="_xlnm._FilterDatabase" localSheetId="${i}" hidden="1">${xmlEscape(
      `${quoted}!$A$${top}:$${lastCol}$${spec.rows.length + top}`)}</definedName>`;
  }).join("");
  const filterName = filters ? `<definedNames>${filters}</definedNames>` : "";
  const each = (make: (n: number, i: number) => string) => specs.map((_s, i) => make(i + 1, i)).join("");
  const files: Record<string, Uint8Array> = {
    "[Content_Types].xml": strToU8(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">`
      + `<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>`
      + `<Default Extension="xml" ContentType="application/xml"/>`
      + `<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>`
      + each((n) => `<Override PartName="/xl/worksheets/sheet${n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`)
      + `<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>`
      + `</Types>`),
    "_rels/.rels": strToU8(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">`
      + `<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>`
      + `</Relationships>`),
    "xl/workbook.xml": strToU8(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="${MAIN_NS}" xmlns:r="${REL_NS}"><bookViews><workbookView/></bookViews>`
      + `<sheets>${each((n, i) => `<sheet name="${xmlEscape(names[i])}" sheetId="${n}" r:id="rId${n}"/>`)}</sheets>${filterName}</workbook>`),
    "xl/_rels/workbook.xml.rels": strToU8(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">`
      + each((n) => `<Relationship Id="rId${n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${n}.xml"/>`)
      + `<Relationship Id="rId${specs.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>`
      + `</Relationships>`),
    "xl/styles.xml": strToU8(STYLES),
    ...Object.fromEntries(specs.map((spec, i) => [`xl/worksheets/sheet${i + 1}.xml`, strToU8(sheetXml(spec))])),
  };
  return zipSync(files, { level: 6 });
}
