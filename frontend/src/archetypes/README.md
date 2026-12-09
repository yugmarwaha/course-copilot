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
- The renderers wrap their text fields in `String(value ?? "")`, so a missing text field renders as an empty string.
- `StatusItemView` shows the badge only when `state` is a string. It colors the badge from `stateStyles`, which knows `covered`, `on_track`, `upcoming`, `behind`, and `unavailable`. Any other string gets a gray badge.
- `QaItemView` labels the choices A, B, C, and so on. The **show answer** button highlights the choice at `correct_index`. A comment in the file says this is the generic display and that the interactive quiz flow is the Quiz page.
- `CardItemView` shows `front`. Each click flips the card between `front` and `back`.

## The registry maps a name to a component

`registry.tsx` holds a `Map<string, ArchetypeRenderer>` that starts with the five entries above. It exports three functions and two types:

- `getRenderer(name)` returns the component, or `undefined` if no renderer is registered.
- `registerArchetype(name, renderer)` adds an entry. It throws an `Error` if the name already has a renderer.
- `UnknownArchetype({ archetype })` is the fallback. It shows an amber box that names the archetype and points to `frontend/src/archetypes/registry.tsx`.
- `ArchetypeRendererProps` and `ArchetypeRenderer` are the prop type and the component type.

`Dashboard.tsx` calls `getRenderer(card.manifest.output_archetype)` once per agent card, not once per item. If the result is `undefined`, the dashboard renders `UnknownArchetype` with `item.archetype` for each item.

## Every shipped renderer shows citations through `SourceRefs`

All five renderers render `<SourceRefs refs={payload.source_refs} />` as their last element. `SourceRefs.tsx` draws one button per ref, labeled `source #<resource_item_id>`. The button tooltip is the `excerpt`, or "structured evidence" when the ref has no excerpt. A click calls `api.resourceItem(id)` and opens a modal. The modal shows the item title, the quoted `excerpt`, the `evidence` object as JSON, and the full item content. The header comment of `SourceRefs.tsx` says every archetype uses it, which is why grounding looks the same across agents.

## Add one new archetype on both sides

`docs/harness.md` allows one new archetype.

1. In `backend/app/core/archetypes.py`, define a schema that subclasses `_ArchetypeBase`, and call `register_archetype(name, schema)`. The base class requires at least one entry in `source_refs` and allows extra fields.
2. In this folder, add a component that takes `ArchetypeRendererProps`.
3. In `registry.tsx`, import the component and call `registerArchetype(name, Component)` below the `registry` map. Use the same name as the backend. The `registry.tsx` header comment says to register the renderer there and not to turn the registry into a `switch` statement.
4. Set `output_archetype` in the agent manifest to that name. The manifest validator in `backend/app/core/manifest.py` rejects any name that `known_archetypes()` does not return.

Only `Dashboard.tsx` imports `registry.tsx`, and no file outside this folder imports a renderer directly. A `registerArchetype` call in a file that nothing imports never runs. The call also reads the `registry` map, so it must run after `registry.tsx` creates that map.

## The five built-in renderers must not change

The five built-in archetypes must keep rendering and verifying exactly as before, because every agent depends on them. The `registry.tsx` header comment says not to modify them.

## Code that uses this folder

- `src/pages/Dashboard.tsx` imports `getRenderer` and `UnknownArchetype`.
- `src/pages/AssignmentTracker.tsx`, `src/pages/Quiz.tsx`, and `src/pages/CheatSheet.tsx` import `SourceRefs` to show citations.
- No other file outside this folder imports from it.
- `src/lib/api.ts` defines `SourceRef`, `ItemPayload`, and `api.resourceItem`, which this folder uses.
- No code calls `registerArchetype` yet.
