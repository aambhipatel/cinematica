"""Shared contract for callers of the SQL builder, independent of the LLM."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Year = Annotated[int, Field(ge=1870, le=2200)]
Minutes = Annotated[int, Field(ge=1, le=5000)]
Name = Annotated[str, Field(min_length=1, max_length=120)]


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    type: Literal["movie", "tv"] | None = None
    title: Name | None = None
    genres: list[Name] | None = Field(None, max_length=12)
    year_min: Year | None = None
    year_max: Year | None = None
    min_rating: float | None = Field(None, ge=0, le=10)
    runtime_min: Minutes | None = None
    runtime_max: Minutes | None = None
    language: Name | None = None
    country: Name | None = None
    people: list[Name] | None = Field(None, max_length=10)
    director: Name | None = None
    award: Literal["won", "nominated", "lost"] | None = None
    sort: Literal["rating", "year", "popularity", "runtime", "vote_count"] | None = None
    limit: int | None = Field(None, ge=1, le=50)
    topic: Name | None = None

    @model_validator(mode="after")
    def consistent(self):
        for low, high in [
            (self.year_min, self.year_max),
            (self.runtime_min, self.runtime_max),
        ]:
            if low is not None and high is not None and low > high:
                raise ValueError("Conflicting bounds")
        return self

    def active(self):
        return self.model_dump(exclude_none=True)
