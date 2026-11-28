"""Seven business data models, shared by HTTP requests and CSV imports."""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

SHANGHAI = timezone(timedelta(hours=8))


def parse_day(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("日期须为 YYYY-MM-DD")
    return date.fromisoformat(value).isoformat()


def parse_time(value):
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}", value):
        raise ValueError("时间须为 YYYY-MM-DD HH:MM:SS，可带时区")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo:
        parsed = parsed.astimezone(SHANGHAI).replace(tzinfo=None)
    return parsed.isoformat(sep=" ")


Day = Annotated[str, BeforeValidator(parse_day)]
Time = Annotated[str, BeforeValidator(parse_time)]
Text = Annotated[str, Field(min_length=1)]
Nonnegative = Annotated[float, Field(ge=0)]
Positive = Annotated[float, Field(gt=0)]
Percent = Annotated[float, Field(ge=0, le=100)]


class BusinessData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class PigHouse(BusinessData):
    house_id: Text
    name: Text
    house_type: Text
    capacity: int = Field(gt=0)
    current_count: int = Field(ge=0)
    area_m2: Positive | None = None
    ventilation: str | None = None


class PigBatch(BusinessData):
    batch_id: Text
    name: Text
    breed: Text
    growth_stage: Text
    count: int = Field(ge=0)
    age_days: int = Field(ge=0)
    avg_weight_kg: Positive
    house_id: Text
    entry_date: Day
    as_of_date: Day

    @model_validator(mode="after")
    def dates_in_order(self):
        if self.entry_date > self.as_of_date:
            raise ValueError("入群日期不能晚于档案日期")
        return self


class BreedingPig(BusinessData):
    pig_id: Text
    breed: Text
    sex: Literal["female", "male"]
    birth_date: Day
    parity: int = Field(ge=0)
    house_id: Text
    status: Text


class FeedingRecord(BusinessData):
    record_id: Text
    batch_id: Text
    date: Day
    count: int = Field(gt=0)
    feed_kg_per_head_day: Nonnegative
    total_feed_kg: Nonnegative
    crude_protein_pct: Percent | None = None
    total_lysine_pct: Percent | None = None
    digestible_energy_mj_kg: Positive | None = None


class GrowthRecord(BusinessData):
    record_id: Text
    batch_id: Text
    date: Day
    avg_weight_kg: Positive
    count: int = Field(gt=0)


class EnvironmentRecord(BusinessData):
    record_id: Text
    house_id: Text
    observed_at: Time
    temperature_c: float
    humidity_pct: Percent | None = None
    ammonia_ppm: Nonnegative | None = None
    co2_ppm: Nonnegative | None = None


class ReproductionRecord(BusinessData):
    record_id: Text
    pig_id: Text
    parity: int = Field(gt=0)
    farrow_date: Day
    wean_date: Day | None = None
    total_born: int = Field(ge=0)
    born_alive: int = Field(ge=0)
    weaned: int | None = Field(default=None, ge=0)
    foster_net: int | None = None

    @model_validator(mode="after")
    def check_litter(self):
        if self.born_alive > self.total_born:
            raise ValueError("活仔数不能超过总产仔数")
        if self.wean_date and self.wean_date < self.farrow_date:
            raise ValueError("断奶日期不能早于分娩日期")
        return self


# This whitelist is also the only source of SQL table/column identifiers.
TABLES = {
    "pig_houses": {"model": PigHouse, "pk": "house_id"},
    "pig_batches": {"model": PigBatch, "pk": "batch_id", "parent": ("house_id", "pig_houses")},
    "breeding_pigs": {"model": BreedingPig, "pk": "pig_id", "parent": ("house_id", "pig_houses")},
    "feeding_records": {"model": FeedingRecord, "pk": "record_id", "parent": ("batch_id", "pig_batches"), "time": "date", "unique": ("batch_id", "date")},
    "growth_records": {"model": GrowthRecord, "pk": "record_id", "parent": ("batch_id", "pig_batches"), "time": "date", "unique": ("batch_id", "date")},
    "environment_records": {"model": EnvironmentRecord, "pk": "record_id", "parent": ("house_id", "pig_houses"), "time": "observed_at", "unique": ("house_id", "observed_at")},
    "reproduction_records": {"model": ReproductionRecord, "pk": "record_id", "parent": ("pig_id", "breeding_pigs"), "time": "farrow_date", "unique": ("pig_id", "parity")},
}
