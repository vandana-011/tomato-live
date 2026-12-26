from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import settings
from app.core import rate_limit
from app.core.permissions import require
from app.database import get_db
from app.models import User
from app.schemas import AskIn, AskOut
from app.services import support_service

router = APIRouter(prefix="/api/support", tags=["support"])


@router.post("/ask", response_model=AskOut)
def ask(data: AskIn, user: User = Depends(require("CUSTOMER")), db: Session = Depends(get_db)):
    rate_limit.hit("support", user.id, settings.rate_support_per_min)
    return support_service.ask(db, user, data.question, data.order_id)
