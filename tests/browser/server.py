"""Ephemeral browser fixture. No live provider or shared course database."""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def main(root):
    os.environ.update(
        APP_ENV="test",
        CORS_ORIGINS="http://127.0.0.1:5173",
        DATABASE_URL="sqlite:///" + root + "/browser.db",
        UPLOAD_DIR=root,
        OPENAI_API_KEY="",
        LLM_PROVIDER="gemini",
    )
    from app.main import app
    from app.database import Base, engine, SessionLocal, job_session
    from app.models import Course, AgentRun, OutputItem, Resource, ResourceItem
    from app.core import queue
    from app.routers import study
    from app.core.llm import LlmClient, LlmResult
    import uvicorn

    assert engine.dialect.name == "sqlite"
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        db.add(Course(id=1, name="Original"))
        db.commit()

    class TestProvider(LlmClient):
        def _call_api(self, model, prompt, response_schema):
            result = {
                "Answer": {
                    "answer": "Plants use light.",
                    "quotes": [{"passage": 1, "excerpt": "Photosynthesis uses light."}],
                },
                "_JudgeResponse": {"supported": True, "reason": "Matches"},
            }[response_schema.__name__]
            return LlmResult("", response_schema.model_validate(result), 1, 1, model)

    study.LlmClient = TestProvider

    def inline(name, fn, row_id):
        if name == "ingestion":
            with job_session(Resource, row_id) as db:
                row = db.get(Resource, row_id)
                if not Path(row.locator).resolve().is_relative_to(Path(root).resolve()):
                    raise ValueError("Fixture only accepts temporary uploads")
                row.items.append(
                    ResourceItem(
                        title=row.title, content_text=Path(row.locator).read_text()
                    )
                )
                row.ingest_status = "ready"
                db.commit()
            return
        with job_session(AgentRun, row_id) as db:
            run = db.get(AgentRun, row_id)
            item = db.query(ResourceItem).first()
            refs = [
                dict(resource_item_id=item.id, excerpt="Photosynthesis uses light.")
            ]
            if run.agent_id == "quiz_agent":
                run.items.append(
                    OutputItem(
                        archetype="qa_item",
                        payload=dict(
                            question="What do plants use?",
                            choices=["Light", "Plastic"],
                            correct_index=0,
                            topic="Plants",
                            source_refs=refs,
                        ),
                    )
                )
            if run.agent_id == "cheat_sheet_agent":
                run.items.append(
                    OutputItem(
                        archetype="text_block",
                        payload=dict(
                            heading="Photosynthesis",
                            body="Plants use light.",
                            source_refs=refs,
                            exam=dict(
                                title="Midterm",
                                date="2027-01-02",
                                items_used=1,
                                undated_items=1,
                            ),
                        ),
                    )
                )
            run.status = "succeeded"
            db.commit()

    queue.enqueue = inline
    uvicorn.run(app, port=8127, host="127.0.0.1", log_level="warning")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        main(root)
