"""Request bodies. Validation here is the API boundary: IDs and quantities
are checked before any SQL runs. Business rules remain in PostgreSQL."""
from __future__ import annotations

import decimal
from typing import List

from pydantic import BaseModel, Field, field_validator, model_validator


class ReceiveItem(BaseModel):
    purchase_order_line_id: int = Field(gt=0)
    quantity: decimal.Decimal = Field(gt=0)


class ReceivePurchaseOrderRequest(BaseModel):
    received_by: str = Field(min_length=1, max_length=100)
    items: List[ReceiveItem] = Field(min_length=1, max_length=50)

    @field_validator("received_by")
    @classmethod
    def strip_received_by(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("received_by must not be blank")
        return v

    @model_validator(mode="after")
    def distinct_lines(self) -> "ReceivePurchaseOrderRequest":
        ids = [i.purchase_order_line_id for i in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("purchase_order_line_id values must be distinct")
        return self


class CompleteProductionRequest(BaseModel):
    quantity: decimal.Decimal = Field(gt=0)


class InsufficientStockSimulationRequest(BaseModel):
    warehouse_id: int = Field(gt=0)
    product_id: int = Field(gt=0)
    quantity: decimal.Decimal = Field(gt=0)


class ConcurrentOrdersRequest(BaseModel):
    sales_order_ids: List[int] = Field(min_length=2, max_length=10)

    @field_validator("sales_order_ids")
    @classmethod
    def positive_ids(cls, v: List[int]) -> List[int]:
        if any(i <= 0 for i in v):
            raise ValueError("sales_order_ids must be positive")
        return v

    @model_validator(mode="after")
    def distinct_ids(self) -> "ConcurrentOrdersRequest":
        if len(self.sales_order_ids) != len(set(self.sales_order_ids)):
            raise ValueError("sales_order_ids must be distinct")
        return self
