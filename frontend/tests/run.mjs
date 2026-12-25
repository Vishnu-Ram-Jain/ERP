// Runs every frontend unit test: `npm test`.
//
// Test files are found, not listed: any `tests/**/*.test.ts` or `.test.tsx` file runs. The run fails
// when a test file did not run at least one test, or when a test is skipped or marked "todo".
//
// CI_REPORT_FILE=<path>  also writes the result as JSON for the CI gate (backend/ci/gate.py).
import { readdirSync, rmSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { run } from "node:test";
import { spec } from "node:test/reporters";

const testsDir = dirname(fileURLToPath(import.meta.url));
const root = resolve(testsDir, "..");
const build = join(root, ".test-build");

const sources = readdirSync(testsDir, { recursive: true })
  .map(String)
  .filter((f) => /\.test\.tsx?$/.test(f))
  .sort();
if (!sources.length) {
  console.error("No frontend test file was found.");
  process.exit(1);
}

// Start clean, so the compiled copy of a deleted or renamed test never runs.
rmSync(build, { recursive: true, force: true });
const tsc = createRequire(import.meta.url).resolve("typescript/bin/tsc");
try {
  execFileSync(process.execPath, [tsc, "-p", join(testsDir, "tsconfig.json")], { cwd: root, stdio: "inherit" });
} catch {
  process.exit(1);
}

const compiled = new Map(sources.map((f) => [join(build, "tests", f.replace(/\.tsx?$/, ".js")), f.split(sep).join("/")]));
const tests = [];
const record = (outcome) => (t) => {
  if (t.details?.type === "suite") return;
  const file = compiled.get(t.file);
  // Node also reports each file as if it were a test; those entries carry the file's own path.
  if (!file || resolve(root, t.name) === t.file) {
    if (outcome === "failed") tests.push({ id: file ?? relative(root, t.name), outcome, seconds: 0 });
    return;
  }
  const state = t.skip !== undefined ? "skipped" : t.todo !== undefined ? "todo" : outcome;
  tests.push({ id: `${file}::${t.name}`, outcome: state, seconds: (t.details?.duration_ms ?? 0) / 1000 });
};

const stream = run({ files: [...compiled.keys()], concurrency: true, cwd: root });
stream.on("test:pass", record("passed"));
stream.on("test:fail", record("failed"));
stream.compose(new spec()).pipe(process.stdout);

stream.on("end", () => {
  const ran = new Set(tests.map((t) => t.id.split("::")[0]));
  const problems = [
    ...sources.map((f) => f.split(sep).join("/")).filter((f) => !ran.has(f)).map((f) => `${f}: no test ran`),
    ...tests.filter((t) => t.outcome !== "passed").map((t) => `${t.id}: ${t.outcome}`),
  ];
  if (process.env.CI_REPORT_FILE) {
    writeFileSync(process.env.CI_REPORT_FILE, JSON.stringify({
      suite: "frontend", commit: process.env.CI_COMMIT ?? "", group: 1, groups: 1,
      files: sources.map((f) => f.split(sep).join("/")), tests, complete: true, exit_status: problems.length ? 1 : 0,
    }, null, 1));
  }
  if (problems.length) {
    console.error(`\nFrontend tests: ${problems.length} problem(s)\n  ${problems.join("\n  ")}`);
    process.exitCode = 1;
  }
});
