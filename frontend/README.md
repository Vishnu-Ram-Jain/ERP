# Silvix ERP — Frontend

React + TypeScript + Vite + Ant Design. Talks to the FastAPI backend; in dev,
Vite proxies `/api` to `http://localhost:8000`.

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
