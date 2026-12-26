# Browser data and state

## api.ts

`courseId` comes from the URL or the last course selection. Every JSON
request and multipart upload includes `X-Course-Id`. `request<T>` rejects
non-2xx responses and handles empty 204 responses. `errorDetail` extracts
the backend message. `api` groups resource, agent, quiz, cost and credential
operations. The [HTTP API guide](../../../backend/app/routers/README.md)
lists their routes.

Uploads send `files`, `relative_paths` and `title` using FormData. The browser
sets the multipart boundary. GitLab and Canvas tokens travel in request
bodies. No token is persisted in browser storage.

## study.ts

`useStudy` reads course tasks, cards, deadlines, quiz topic counts and
resource totals. Its `act` helper runs a mutation and refreshes the view.
`send` wraps JSON mutations. `calendar` sends the same course header when
downloading a blob and revokes its object URL after download. `today`
uses local dates to avoid shifting review days around midnight.

## cheatSheet.ts

`entriesFromItems` preserves output order and deduplicates by the first
citation ID and excerpt. `pinnedEntries` and `reorderPinned` resolve the
browser's saved keys. Course 1 retains the legacy `cheat-sheet:<title>|<date>`
key. Other courses prefix it with `course:<id>:`. The 70-line page estimate
uses 95 characters per line. `sheetText` creates a plain-text copy.
