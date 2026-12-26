from uuid import UUID
from fastapi import APIRouter, HTTPException

from ..auth import User
from ..dependencies import Database
from ..schemas import TicketDetails

router = APIRouter()


@router.get("/tickets")
def list_tickets(user: User, store: Database) -> list[TicketDetails]:
    return [TicketDetails.model_validate(row) for row in store.tickets(user)]


@router.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: UUID, user: User, store: Database) -> TicketDetails:
    rows = store.tickets(user, str(ticket_id))
    if not rows:
        raise HTTPException(404, "Ticket unavailable.")
    return TicketDetails.model_validate(rows[0])
