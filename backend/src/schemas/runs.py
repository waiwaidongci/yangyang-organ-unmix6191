from pydantic import BaseModel, ConfigDict, Field

from src.constants.workflow import RunStatus


class RunCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    label: str = Field(min_length=2, max_length=140)
    dataset_id: int = Field(gt=0)
    settings: dict[str, float] = Field(default_factory=dict, max_length=20)


class RunExclude(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    samples: list[int] = Field(min_length=1, max_length=5000)
    label: str | None = Field(default=None, min_length=2, max_length=140)


class RunInfo(BaseModel):
    id: int
    label: str
    dataset_id: int
    created_at: str
    status: RunStatus
    settings: dict
    decision: str | None
    parent_id: int | None = None
    root_id: int | None = None
    revision: int = 0
    excluded_samples: list[int] = Field(default_factory=list)
    superseded_at: str | None = None
    superseded_by: int | None = None
