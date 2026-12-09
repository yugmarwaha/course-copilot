# frontend/src/

This folder holds the Course Copilot web app, a React 18 single-page app written in TypeScript, built with Vite, and styled with Tailwind CSS. It shows agent output on a dashboard and lets the user manage course resources. Each subfolder has its own README, and this file shows how they fit together.

## The app boots from index.html in three steps

1. `frontend/index.html` runs an inline script before first paint. The script adds the `dark` class to `<html>` when the saved theme is `"dark"`, or when no theme is saved and the system prefers dark. Then the page loads `/src/main.tsx` as a module.
2. `main.tsx` imports `index.css` and renders `App` into `#root`, inside `React.StrictMode` and a `BrowserRouter` from react-router-dom.
3. `App.tsx` draws the header with one `NavLink` per page and the `ThemeToggle` button. Its `<Routes>` block maps `/` to `Dashboard`, `/resources` to `Resources`, `/assignments` to `AssignmentTracker`, `/quiz` to `Quiz`, and `/cheat-sheet` to `CheatSheet`.

## Each subfolder owns one layer

| Folder | What lives there | README link |
|---|---|---|
| `pages/` | The top-level pages `Dashboard`, `Resources`, `AssignmentTracker`, `Quiz`, and `CheatSheet`, which `App.tsx` routes by hand | [pages README](pages/README.md) |
| `components/` | The shared components `CostPanel`, `TagChips`, and `ItemTree` | [components README](components/README.md) |
| `lib/` | `api.ts`, which holds the `api` object and the types that mirror `backend/app/schemas/api.py` | [lib README](lib/README.md) |
| `archetypes/` | The five output renderers, `SourceRefs`, and the registry in `registry.tsx` | [archetypes README](archetypes/README.md) |

## Data flows from a page through lib/api.ts to the backend

- A page calls a function on the `api` object, such as `api.dashboard()` or `api.triggerRun()` in `Dashboard.tsx`. Only `lib/api.ts` calls `fetch`.
- `api.ts` requests relative paths under `/api`. In development, `vite.config.ts` proxies `/api` to `BACKEND_ORIGIN`, which defaults to `http://backend:8000`.
- `Dashboard.tsx` calls `getRenderer(card.manifest.output_archetype)` from `archetypes/registry.tsx` once per agent card. If no renderer exists, it renders `UnknownArchetype`.
- Every shipped renderer renders `SourceRefs` as its last element. A click on a citation calls `api.resourceItem(id)` to show the cited source.

The [lib README](lib/README.md) lists every `api` function and its endpoint. The [archetypes README](archetypes/README.md) describes the registry and `SourceRefs`.

## Three scripts run the app, and CI type-checks it

`package.json` defines three scripts. Run them from `frontend/`.

| Command | What it does |
|---|---|
| `npm run dev` | Starts the Vite dev server. Outside docker compose, set `BACKEND_ORIGIN=http://localhost:8000`. |
| `npm run build` | Runs `tsc -b` and then `vite build`. |
| `npm run preview` | Serves the built app with `vite preview`. |

No script only type-checks. The `frontend-typecheck` job in `.gitlab-ci.yml` runs `npm install --prefix frontend` and then `npx tsc --noEmit` from `frontend/` in merge request pipelines. `tsconfig.json` sets `strict`, `noUnusedLocals`, and `noUnusedParameters`.

## Tailwind classes style the app, with a class-based dark mode

- `tailwind.config.ts` sets `darkMode: "class"` and scans `index.html` and every `.ts` and `.tsx` file under `src/`. The theme has no extensions.
- `index.css` holds the three `@tailwind` directives. It sets `color-scheme` to `light` on `:root` and to `dark` when `<html>` has the `dark` class.
- `ThemeToggle` in `App.tsx` toggles the `dark` class on `<html>` and saves `"dark"` or `"light"` under the `theme` key in `localStorage`.
- Most color classes have a `dark:` partner, such as `bg-white dark:bg-slate-900`. The [components README](components/README.md) names the one exception.

## Adding pages and archetypes

- The Assignment Tracker page is at `/assignments`. It shows the tool-call trace through `api.runToolCalls()`.
- `docs/harness.md` section 2 allows one new archetype and requires the five built-in archetypes to keep rendering exactly as before. The [archetypes README](archetypes/README.md) lists the steps.
- `backend/app/routers/dashboard.py` returns one card per agent whose manifest sets `dashboard_widget=True`. A new agent with that flag appears on `Dashboard` with no frontend change, as long as it uses a registered archetype.
