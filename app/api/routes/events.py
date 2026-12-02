"""Event history and verified compensating rollback routes."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.dependencies import get_event_ledger, get_impact_simulator
from app.models.schemas import (
    EventType,
    MemoryEventRecord,
    RollbackRequest,
    RollbackResponse,
)
from app.services.event_ledger import EventLedger
from app.services.impact_simulator import DependencyImpactSimulator


router = APIRouter(prefix="/events", tags=["events"])


class RollbackPayload(BaseModel):
    """HTTP request body for rolling back an event identified by path parameter."""

    operator_note: str = Field(min_length=1)
    actor: str = Field(default="operator", min_length=1)
    tx_time: Optional[datetime] = None
    dry_run: bool = False
    confirm_high_impact: bool = False


@router.get("", response_model=list[MemoryEventRecord])
def list_events(
    lineage_id: Optional[UUID] = Query(default=None),
    event_type: Optional[EventType] = Query(default=None),
    ledger: EventLedger = Depends(get_event_ledger),
) -> list[MemoryEventRecord]:
    """List immutable governance events in monotonic sequence order."""
    return ledger.list_events(lineage_id=lineage_id, event_type=event_type)


@router.get("/{event_id}")
def get_event_detail(
    event_id: UUID,
    ledger: EventLedger = Depends(get_event_ledger),
) -> dict:
    """Retrieve a single immutable event and its derived reverted status."""
    event = ledger.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail=f"Event not found: {event_id}")

    return {
        "event": event,
        "derived_is_reverted": ledger.is_event_reverted(event_id),
        "targeting_events": ledger.get_events_targeting(event_id),
    }


@router.post("/{event_id}/rollback", response_model=RollbackResponse)
def rollback_event(
    event_id: UUID,
    payload: RollbackPayload,
    ledger: EventLedger = Depends(get_event_ledger),
    simulator: DependencyImpactSimulator = Depends(get_impact_simulator),
) -> RollbackResponse:
    """Execute a dry-run or confirmed compensating rollback for an event."""
    if ledger.get_event(event_id) is None:
        raise HTTPException(status_code=404, detail=f"Event not found: {event_id}")

    req = RollbackRequest(
        event_id=event_id,
        operator_note=payload.operator_note,
        actor=payload.actor,
        tx_time=payload.tx_time,
        dry_run=payload.dry_run,
        confirm_high_impact=payload.confirm_high_impact,
    )
    response = ledger.rollback_event(req, simulator=simulator)

    if not response.success:
        reason = response.rejected_reason or ""
        if reason in ("DRY_RUN_ROLLBACK_PREVIEW", "AWAITING_HIGH_IMPACT_ROLLBACK_CONFIRMATION"):
            return response
        if "not eligible" in reason.lower() or "tx_time" in reason.lower():
            raise HTTPException(status_code=400, detail=response.model_dump(mode="json"))
        raise HTTPException(status_code=409, detail=response.model_dump(mode="json"))

    return response

