# Shared components

| Component | Responsibility |
|---|---|
| CalendarArt | A small calendar showing the local date when the schedule is empty. |
| CostPanel | Fetches the course cost summary every ten seconds. Expands into calls, token counts, estimated cost by agent and purpose, and cache hits. |
| ItemTree | Builds a sorted tree from resource item paths. Folder edits apply tags to descendants through the bulk endpoint. |
| TagChips | Shows current tags and a draft editor. Apply saves the selection, Cancel discards it. |

The resource page owns API mutations. The [renderers](../archetypes/README.md)
share the source reader. Task rows, progress and study notices live in
`pages/Study.tsx`. Shared styles and print rules live in `index.css`.
