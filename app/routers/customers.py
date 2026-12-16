"""Customer registration and identity. The API key is the only credential returned."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_customer
from app.models import Customer
from app.schemas import CustomerCreate, CustomerCreated, CustomerOut
from app.security import hash_api_key, new_api_key

router = APIRouter(tags=["customers"])


@router.post("/customers", response_model=CustomerCreated, status_code=201)
def register_customer(payload: CustomerCreate, db: Session = Depends(get_db)) -> CustomerCreated:
    api_key = new_api_key()
    customer = Customer(name=payload.name.strip(), api_key_hash=hash_api_key(api_key))
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return CustomerCreated(id=customer.id, name=customer.name, api_key=api_key)


@router.get("/me", response_model=CustomerOut)
def read_me(customer: Customer = Depends(get_current_customer)) -> CustomerOut:
    return CustomerOut(id=customer.id, name=customer.name)
