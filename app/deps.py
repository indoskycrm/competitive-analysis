"""Shared FastAPI dependencies."""

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Customer
from app.security import hash_api_key


def get_current_customer(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Customer:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")
    customer = (
        db.query(Customer).filter(Customer.api_key_hash == hash_api_key(token)).one_or_none()
    )
    if customer is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")
    return customer
