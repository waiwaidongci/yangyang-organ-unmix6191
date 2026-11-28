from pydantic import BaseModel, ConfigDict, Field

from src.constants.workflow import Decision


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    decision: Decision
    note: str = Field(min_length=4, max_length=1000)


class ReviewInfo(ReviewCreate):
    run_id: int
    created_at: str


class SignoffCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    idempotency_key: str = Field(min_length=1, max_length=120)
    note: str = Field(min_length=4, max_length=1000)


class SettlementEntryInfo(BaseModel):
    first_sample: int
    last_sample: int
    component: str
    channel: str
    value: float | None
    signed_before: float
    adjustment: float
    reversed: bool = False


class SignoffInfo(BaseModel):
    id: int
    run_id: int
    root_id: int
    idempotency_key: str
    note: str
    created_at: str
    entries: list[SettlementEntryInfo]
