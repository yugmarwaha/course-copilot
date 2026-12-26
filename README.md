# Course Copilot

A self-hosted study workspace for your courses. Turn syllabi and notes into a weekly plan, ask questions with citations, and save missed quiz questions as flashcards.

![Course overview in dark mode showing tasks, quiz accuracy, covered topics and deadlines](docs/screenshots/overview.webp)

| [Study plan](docs/screenshots/study-plan.webp) | [Ask Copilot](docs/screenshots/ask-copilot.webp) |
| --- | --- |
| ![A seven-day plan with upcoming work and quiz scores by topic](docs/screenshots/study-plan.webp) | ![A conversation about graph traversal with quotes from lecture notes](docs/screenshots/ask-copilot.webp) |

*Screenshots use sample course data. Select a view above to see it at full size.*

## Run locally

Install Docker with Compose. From the project root, create your configuration if you don't already have one.

```sh
cp -n .env.template .env
```

In `.env`, set `OPENAI_API_KEY`, replace both MySQL password placeholders, and use the same app password in `MYSQL_PASSWORD` and `DATABASE_URL`. Keep `.env` private.

```sh
docker compose up --build
```

Open [Course Copilot](http://127.0.0.1:5173), select **New course**, then upload a syllabus or [sample notes](sample_resources/) under **Resources**. You can also import Canvas assignments, check GitLab project progress, export deadlines to your calendar and print a cited cheat sheet.

**Privacy:** This is a single-user app without sign-in. Keep it on a trusted network. Course data is stored locally, but AI features send course material to the configured provider and may incur charges. OpenAI also embeds extracted text on the first chat request.

<details>
<summary>Use Gemini or run without an API key</summary>

- **Gemini on Vertex AI** — Enable Vertex AI, run `gcloud auth application-default login`, and set `LLM_PROVIDER=gemini`, `GOOGLE_CLOUD_PROJECT` and `GCLOUD_CONFIG_DIR` in `.env`. Leave `LLM_BASE_URL` blank.
- **Local demo** — Set `LLM_BASE_URL=http://mock-llm:9000` in `.env` and run `docker compose --profile mock up --build`. The mock returns simulated responses.

After changing providers, clear any model overrides and rerun the appropriate Compose command.

</details>

## Developer links

[API docs](http://127.0.0.1:8000/docs) · [Frontend](frontend/src/README.md) · [Backend](backend/app/README.md) · [Agent architecture](docs/harness.md) · [Tests](tests/README.md)
