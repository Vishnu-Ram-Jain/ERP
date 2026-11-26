# Silvix ERP — Frontend

React + TypeScript + Vite + Ant Design. Talks to the FastAPI backend; in dev,
Vite proxies `/api` to `http://localhost:8000`.

## Requirements

- **Tested:** Node.js **22.20** (Windows) — the only runtime this project has been
  built and tested on. Use Node 22.
- **Not verified:** any other version. Vite 6 itself declares `^18 || ^20 || >=22`,
  but that is the toolchain's claim, not a tested guarantee for this project (Node 18 is
  also end-of-life). No `engines` field pins a version and there is no CI.

## Setup

```powershell
cd frontend
npm install
```

## Run (dev)

Make sure the backend is running first (see `../backend/README.md`), then:

```powershell
npm run dev
```

Open http://localhost:5173 and sign in with `admin` / `admin123`.

## Build (production)

```powershell
npm run build      # type-checks, then builds to dist/
npm run preview    # serve the built app locally
```

## Tests

```powershell
npm test           # unit tests (tests/*.test.ts)
```

The tests are compiled by the project's TypeScript into `.test-build/` (git-ignored)
and run with Node's built-in test runner, so they need no extra dependency and do not
rely on Node's TypeScript type stripping (verified on Node 22.20 with stripping
disabled). They have been run only on Node 22.20.

## Layout

```
src/
  core/         api client (JWT + refresh), auth context, query client
  components/   AppLayout (shell), ProtectedRoute, LiveRateWidget
  features/
    auth/       LoginPage
    dashboard/  DashboardPage
    metal-rates/ RateEntryPage + typed API hooks
  theme.ts      Ant Design theme (silver/slate + teal)
  App.tsx       routes
  main.tsx      providers (AntD, React Query, Router, Auth)
```

## Notes

- `VITE_API_BASE_URL` (optional) overrides the API base; defaults to `/api` (proxied).
- RBAC in the UI: `useAuth().can("permission:code")` hides/disables controls the
  user lacks permission for. The server remains the source of truth.
