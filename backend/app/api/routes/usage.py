from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_editable_brand, get_brand
from app.core.db import get_db
from app.models import Brand
from app.services.usage import usage_summary
from app.services.policy import account_usage

router = APIRouter(tags=["usage"])


@router.get("/usage/workspace")
def get_account_usage(db: Session = Depends(get_db)):
    return account_usage(db)


class BudgetIn(BaseModel):
    monthly_token_budget: int = Field(ge=0, description="0 = unlimited")


@router.get("/brands/{brand_id}/usage")
def get_usage(brand: Brand = Depends(get_brand), db: Session = Depends(get_db)):
    return usage_summary(db, brand.id, brand)


@router.put("/brands/{brand_id}/usage/budget")
def set_budget(body: BudgetIn, brand: Brand = Depends(get_editable_brand), db: Session = Depends(get_db)):
    brand.settings = {**(brand.settings or {}), "budget": {"monthly_token_budget": body.monthly_token_budget}}
    db.commit()
    return {"monthly_token_budget": body.monthly_token_budget}
