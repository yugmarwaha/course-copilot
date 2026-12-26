from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.agent_state import agent_state
from app.core.read_cache import snapshot
from app.database import get_db
from app.routers.costs import cost_summary
from app.routers.study import overview as study_overview
from app.schemas.api import (
    AgentRunOut,
    DashboardCard,
    OutputItemOut,
    AgentOut,
    CostSummary,
)

router = APIRouter(prefix="/api", tags=["dashboard"])


def widgets(agents, outputs):
    cards = []
    for agent in agents:
        if not agent.manifest.dashboard_widget:
            continue
        run = outputs.get(agent.manifest.agent_id)
        cards.append(
            DashboardCard(
                manifest=agent.manifest,
                run=AgentRunOut.model_validate(run) if run else None,
                items=[
                    OutputItemOut.model_validate(item)
                    for item in run.items
                    if item.verification_status == "verified"
                ]
                if run
                else [],
                stale=agent.stale,
            )
        )
    return cards


@router.get("/dashboard", response_model=list[DashboardCard])
def dashboard(db: Session = Depends(get_db)):
    return snapshot(
        db, "dashboard", list[DashboardCard], lambda: widgets(*agent_state(db))
    )


class Overview(BaseModel):
    dashboard: list[DashboardCard]
    agents: list[AgentOut]
    study: dict
    costs: CostSummary


@router.get("/overview", response_model=Overview)
def overview(db: Session = Depends(get_db), compact: bool = False):
    def build():
        agents, outputs = agent_state(db)
        return Overview(
            dashboard=widgets(agents, outputs),
            agents=agents,
            study=study_overview(db, compact),
            costs=cost_summary(db),
        )

    return snapshot(db, "overview/compact" if compact else "overview", Overview, build)
