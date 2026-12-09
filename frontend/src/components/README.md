# frontend/src/components/

This folder holds the shared React components that pages reuse. Each file exports one named component. The archetype views that render agent output live in `frontend/src/archetypes/`, not here. See the [archetypes README](../archetypes/README.md).

## Components

| Component | File | What it renders | Key props |
|---|---|---|---|
| `CostPanel` | `CostPanel.tsx` | The cost-accounting card: total spend, LLM call count, runs served from cache, cost by purpose, and a table of calls, tokens, and cost per agent | none |
| `TagChips` | `TagChips.tsx` | The tags of one resource item as chips, plus an editor that toggles tags from the vocabulary | `tags`, `vocabulary`, `onChange(tags)` |
| `ItemTree` | `ItemTree.tsx` | A collapsible folder tree of a multi-item resource, with a `TagChips` row on every file and every folder | `items`, `vocabulary`, `onSaveTags(itemId, tags)`, `onBulkTags(pathPrefix, tags)` |

- `CostPanel` renders nothing until the first response arrives. It renders the per-agent table only when `by_agent` has at least one row.
- `TagChips` keeps an unsaved `draft` in local state. The **save** button passes the draft to `onChange`, and **cancel** drops it.
- `ItemTree` builds the tree from each `ResourceItem.path` in `buildTree`. It sorts folders by name and files by path. Folders start closed. A folder row shows only the tags that every file under it shares (`sharedTags`). Saving on a folder row calls `onBulkTags` with the folder path.
- `FileRow` and `DirNode` are private helpers inside `ItemTree.tsx`. Nothing else imports them.

## Only CostPanel calls the API

`CostPanel` imports `api` from `frontend/src/lib/api.ts`. It calls `api.costs()`, which fetches `/api/costs/summary`, once on mount and then every 10 seconds. It ignores fetch errors.

`TagChips` and `ItemTree` make no requests. `ItemTree` imports only the `ResourceItem` type from `lib/api.ts`, and `TagChips` imports nothing from it. The parent page owns the data and passes callbacks that do the saving.

## Styling uses Tailwind classes with a dark variant

- Every component styles itself with Tailwind utility classes in `className`. The folder has no CSS files.
- Dark mode uses the `class` strategy from `tailwind.config.ts`. `App.tsx` toggles the `dark` class on the root element.
- Almost every color class has a `dark:` partner, for example `text-slate-500 dark:text-slate-400`. The one exception is the selected tag in the `TagChips` editor, which is `bg-blue-600 text-white` in both themes.
- `CostPanel` uses the same card classes as the page sections: `rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 shadow-sm`.
- Tag chips are `rounded-full px-2 py-0.5 text-xs`. A saved tag is blue.
- `ItemTree` sets indentation with an inline `paddingLeft` of 16 pixels per depth level.

## The shipped components share one layout

These patterns hold for all three files. No file in the repo states them as rules.

1. Each component lives in one `.tsx` file named after it and uses a named export. No file here uses a default export.
2. Each component types its props inline in the function signature.
3. `CostPanel` and `ItemTree` import backend types from `../lib/api`. No component calls `fetch` directly. `CostPanel` loads data through the `api` object in `lib/api.ts`.
4. `TagChips` and `ItemTree` take callback props for saving, and the page decides when to refresh.

## Code that uses this folder

- `frontend/src/pages/Dashboard.tsx` renders `<CostPanel />` with no props.
- `frontend/src/pages/Resources.tsx` renders `TagChips` for a resource with exactly one item. It renders `ItemTree` when you expand a resource with more than one item. Its `saveTags` calls `api.updateItemTags`, and its `onBulkTags` callback calls `api.bulkUpdateTags`. Both then call `refresh()`.
- `ItemTree.tsx` imports `TagChips` from this folder.
- The frontend has no test files and no test script in `package.json`.
