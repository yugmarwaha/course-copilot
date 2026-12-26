# Web application

React, TypeScript, React Router, Vite and Tailwind power the nine-page study
workspace. From `frontend/`, use `npm ci`, then `npm run build` to type-check
and produce the static bundle. For a standalone dev server use
`BACKEND_ORIGIN=http://localhost:8000 npm run dev`. Compose proxies `/api`
to the backend service and isolates Linux dependencies in a named volume.

## Navigation and appearance

`main.tsx` opens the last course for unprefixed routes, then mounts the
router at `/c/{id}`. `App.tsx` loads the course list, renders the sidebar
and hosts the course editor. Switching courses opens a new document. Each
tab keeps its own immutable course ID while requests finish. Unknown courses
offer a way back to course 1.

`index.css` defines shared spacing, typography, controls and six palettes.
The overview illustration follows the selected palette. The sidebar becomes
a drawer at 1,000 pixels. Two-column views stack below 761 pixels. The theme
toggle persists a light or dark preference. Printing hides the navigation.

- [Pages](pages/README.md) cover workspace workflows.
- [Components](components/README.md) contain reusable visuals and file controls.
- [Client helpers](lib/README.md) select the course and send requests.
- [Renderers](archetypes/README.md) display verified agent output and sources.
- [Browser checks](../../tests/README.md) exercise the responsive layouts and workflows.
