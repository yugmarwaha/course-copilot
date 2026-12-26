# Verification

Run these commands from the project root with the development virtual
environment active. The standard suite uses SQLite, recorded queues and
simulated model responses. It requires no provider credentials.

```sh
python -m pytest tests -q
ruff check backend tests mock_llm
ruff format --check backend tests mock_llm
npm run build --prefix frontend
```

`integration/test_courses.py` covers course boundaries, including worker
ownership, cache hits, direct IDs and aggregate costs. It also exercises
a populated database upgrade, retrieval and citation rejection, quiz
weaknesses, review intervals, paginated Canvas fixtures and calendar output.

## Browser regression

With Chrome installed and the frontend running at http://127.0.0.1:5173,
run the following. The script starts a temporary API on 127.0.0.1:8127,
redirects browser requests to that API and stops it on exit. It uses
synthetic material and deterministic model responses.

```sh
tools=$(mktemp -d)
npm install --prefix "$tools" playwright
NODE_PATH="$tools/node_modules" sh tests/browser/run.sh
```

The suite checks all nine pages at 375, 820 and 1280 pixels in light and
dark mode for horizontal overflow. It then exercises creation, switching,
task completion, flashcards, file upload, cited chat, quiz review, pins,
calendar download and mobile navigation.

## Optional live OpenAI check

This uses billable OpenAI requests and requires the running Compose backend
and a configured key. It runs both worker functions inline in an isolated
process using synthetic materials and temporary SQLite. It leaves the main
course database and Redis queues untouched.

```sh
docker compose exec -T backend python -u - < tests/live_study.py
```

The check requires a verified deadline, two cited answers, a submitted quiz,
verified sheet entries and an empty control course. It checks reuse of
embeddings and prints the actual number of calls and estimated list-price
cost. Outputs and costs can vary between runs.
