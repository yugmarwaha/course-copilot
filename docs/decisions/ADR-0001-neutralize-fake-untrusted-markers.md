# ADR-0001: Neutralize fake markers in `wrap_untrusted`

- **Date:** 2026-11-04
- **Status:** accepted
- **Code:** `backend/app/core/untrusted.py`

## Problem

Resource text (crawled pages, notes, repo files) goes into AI prompts inside
`<untrusted_content>` markers. The text itself can contain a fake
`</untrusted_content>` to end the block early and make the lines after it look
like real instructions (prompt injection).

## Decision

Before wrapping, find every marker-like string in the content, in any letter
case and with stray spaces (`<\s*/?\s*untrusted_content`), and replace only its
`<` with `&lt;`. Escape `source` with `html.escape` so it can't break the
opening marker. Then wrap in exactly one real pair of markers.

## Rejected

| Option | Why not |
|---|---|
| Escape every `<` and `>` in the content | Garbles HTML and code, which we crawl and read a lot |
| Random marker per call (e.g. `<data-8f3a>`) | The docstring fixes the exact `<untrusted_content>` format |
| Delete fake markers | The contract says don't drop text |
| Encode the content (e.g. base64) | The model must read the text; encoding defeats the purpose |
| Put data in a separate API message | The contract is a function returning one string |

## Consequences

- Content stays readable; only the `<` of fake markers changes.
- Markers lower the odds an injection works but don't stop it. The tool
  allowlist, path checks and step budget must still hold.
