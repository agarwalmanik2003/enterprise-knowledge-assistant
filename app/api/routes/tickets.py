from uuid import UUID
from fastapi import APIRouter, HTTPException

from ..auth import User
from ..dependencies import Database
from ..schemas import Ticket

router = APIRouter()


@router.get("/tickets")
def list_tickets(user: User, store: Database) -> list[Ticket]:
    return [Ticket.model_validate(row) for row in store.tickets(user)]


@router.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: UUID, user: User, store: Database) -> Ticket:
    rows = store.tickets(user, str(ticket_id))
    if not rows:
        raise HTTPException(404, "Ticket unavailable.")
    return Ticket.model_validate(rows[0])
