# frontend/src/archetypes/

This folder renders agent output items in the browser. `registry.tsx` maps an archetype name to a React component. `Dashboard.tsx` picks one renderer per agent card from `card.manifest.output_archetype`, so it needs no code for any specific agent. This lets any agent display correctly, as long as it uses a registered archetype. The docstring of `backend/app/core/archetypes.py` calls `registry.tsx` the mirror of that file.

## Five built-in renderers

| Archetype | Component and file | Fields it renders |
|---|---|---|
| `timeline_item` | `TimelineItemView` in `TimelineItemView.tsx` | `date`, `title`, `description` |
| `status_item` | `StatusItemView` in `StatusItemView.tsx` | `label`, `detail`, and an optional `state` badge |
| `qa_item` | `QaItemView` in `QaItemView.tsx` | `question`, `choices`, `correct_index` |
| `card_item` | `CardItemView` in `CardItemView.tsx` | `front`, `back` |
| `text_block` | `TextBlockView` in `TextBlockView.tsx` | `heading`, `body` |

- Every renderer takes `ArchetypeRendererProps`, which `registry.tsx` defines as `{ payload: ItemPayload }`. `ItemPayload` comes from `src/lib/api.ts`.
- Status badges use the shared `data-state` styles in `index.css`.
- The generic question view reveals the correct choice on demand. The
  interactive quiz uses its own server-scored attempt workflow.
- The card view toggles between its front and back.

## The registry maps a name to a component

`registry.tsx` holds a `Map<string, ArchetypeRenderer>` that starts with the five entries above. It exports three functions and two types:

- `getRenderer(name)` returns the component, or `undefined` if no renderer is registered.
- `registerArchetype(name, renderer)` adds an entry. It throws an `Error` if the name already has a renderer.
- `UnknownArchetype({ archetype })` is the fallback. It shows a notice that names the archetype and points to `frontend/src/archetypes/registry.tsx`.
- `ArchetypeRendererProps` and `ArchetypeRenderer` are the prop type and the component type.

`Dashboard.tsx` calls `getRenderer(card.manifest.output_archetype)` once per agent card, not once per item. If the result is `undefined`, the dashboard renders `UnknownArchetype` with `item.archetype` for each item.

## Every shipped renderer shows citations through `SourceRefs`

All five views use `SourceRefs`. Each button opens a native dialog and
requests the source through `api.resourceItem` in the selected course.
The reader shows the quoted excerpt, structured evidence when present and
the stored text. Escape closes the dialog. A removed source displays an
availability message.

## Register archetypes on both sides

See `docs/harness.md` for the output contract.

1. In `backend/app/core/archetypes.py`, define a schema that subclasses `_ArchetypeBase`, and call `register_archetype(name, schema)`. The base class requires at least one entry in `source_refs` and allows extra fields.
2. In this folder, add a component that takes `ArchetypeRendererProps`.
3. In `registry.tsx`, import the component and call `registerArchetype(name, Component)` below the `registry` map. Use the same name as the backend. The `registry.tsx` header comment says to register the renderer there and not to turn the registry into a `switch` statement.
4. Set `output_archetype` in the agent manifest to that name. The manifest validator in `backend/app/core/manifest.py` rejects any name that `known_archetypes()` does not return.

Only `Dashboard.tsx` imports `registry.tsx`, and no file outside this folder imports a renderer directly. A `registerArchetype` call in a file that nothing imports never runs. The call also reads the `registry` map, so it must run after `registry.tsx` creates that map.

## The five built-in renderers must not change

The five built-in archetypes must keep rendering and verifying exactly as before, because every agent depends on them. The `registry.tsx` header comment says not to modify them.

## Code that uses this folder

- `src/pages/Dashboard.tsx` imports `getRenderer` and `UnknownArchetype`.
- `src/pages/AssignmentTracker.tsx`, `src/pages/Quiz.tsx`, `src/pages/CheatSheet.tsx` and `src/pages/Study.tsx` import `SourceRefs` to show citations.
- No other file outside this folder imports from it.
- `src/lib/api.ts` defines `SourceRef`, `ItemPayload`, and `api.resourceItem`, which this folder uses.
- No code calls `registerArchetype` yet.
