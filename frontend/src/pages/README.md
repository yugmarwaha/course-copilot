# Course pages

All routes are relative to `/c/{courseId}`. Navigation and course selection
live in `App.tsx`. Each course switch resets page state. The API persists
course data, except for browser-local pin order and device preferences.

| Route | Component | Behavior |
|---|---|---|
| / | Dashboard | Course metrics, editable name, up next, study shortcuts, verified dashboard widgets and AI usage. Refresh forces an agent run. Week filters apply to dated items. |
| /resources | Resources | Drop files, choose folders, add web links or GitLab repositories, search titles and tags, edit tags, reprocess and remove resources. Private GitLab access uses one encrypted account token. |
| /assignments | AssignmentTracker | Imported and manual tasks, course dates, project checks, evidence and tool history. The repository window spans seven days back through thirty days ahead. |
| /planner | Planner | Select a day, schedule tasks, choose session length, generate a week, complete tasks and view quiz accuracy by topic. |
| /chat | Chat | Ask follow-up questions, open quoted sources and clear course history. Reads the latest 50 turns. |
| /quiz | Quiz | Choose a scope, count and format, answer one question at a time, submit for server scoring, filter mistakes and save a question and correct answer to the deck. Past attempts reopen for review or answering. Unsubmitted selections are local to the mounted page. |
| /cards | Flashcards | Create and delete cards, reveal answers and submit Again, Good or Easy. The review queue uses the browser's calendar day. |
| /cheat-sheet | CheatSheet | Generate entries for a timeline exam, inspect evidence, pin, reorder with drag or arrow buttons, copy or print. The meter estimates space rather than exact printer pagination. |
| /integrations | Integrations | Import Canvas assignments using a one-time token and download an iCalendar snapshot. |

`Study.tsx` exports Planner, Chat, Flashcards, Integrations and reusable
task and progress views. Dashboard and AssignmentTracker refresh agent
state every five seconds. Resources polls ingestion every five seconds.
Quiz and CheatSheet poll an active job every two seconds. Leaving the
waiting view does not cancel server work.
