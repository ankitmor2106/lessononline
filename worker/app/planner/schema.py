"""Strict JSON models for the annotation plan."""

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

TokenTarget = Annotated[str, StringConstraints(min_length=1, pattern=r"^t\d+$")]
ItemId = Annotated[str, StringConstraints(min_length=1, max_length=40)]
ShortText = Annotated[str, StringConstraints(min_length=1, max_length=300)]
MAX_PLAN_ITEMS = 120


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Write(StrictModel):
    id: ItemId
    type: Literal["write"]
    text: ShortText
    anchor_start: int = Field(ge=0)
    anchor_end: int = Field(ge=0)
    line_hint: int | None = Field(default=None, ge=0)
    indent: float | None = Field(default=None, ge=0, le=2)
    color: Literal["red", "black"] | None = None
    connector_from: ItemId | None = None
    reason: str = Field(default="", max_length=200)


class Mark(StrictModel):
    id: ItemId
    type: Literal["mark"]
    kind: Literal["underline", "wavy", "circle", "box", "arrow", "tick", "highlight"]
    target: list[TokenTarget] | ItemId
    anchor_start: int = Field(ge=0)
    anchor_end: int = Field(ge=0)
    color: Literal["red", "black", "yellow"] = "black"
    arrow_to: ItemId | None = None
    reason: str = Field(default="", max_length=200)


class Hover(StrictModel):
    id: ItemId
    type: Literal["hover"]
    target: list[TokenTarget] | ItemId | None = None
    anchor_start: int = Field(ge=0)
    anchor_end: int = Field(ge=0)
    reason: str = Field(default="", max_length=200)


PlanItem = Annotated[Union[Write, Mark, Hover], Field(discriminator="type")]


class Plan(StrictModel):
    version: Literal[1]
    language: str = Field(min_length=1, max_length=30)
    items: list[PlanItem] = Field(max_length=MAX_PLAN_ITEMS)
    warnings: list[str] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def unique_item_ids(self) -> "Plan":
        ids = [item.id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Plan item ids must be unique")
        return self

