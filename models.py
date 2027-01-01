"""Strict Pydantic input models for Asterwise MCP tools."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Annotated, Any, Union

from pydantic import BaseModel, BeforeValidator, ConfigDict, Discriminator, Field, Tag, field_validator


_DATE_SHAPE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _parse_date(v: str, example: str = "") -> datetime:
    """Parse YYYY-MM-DD, telling a wrong format apart from a date that does not exist."""
    if not isinstance(v, str) or not _DATE_SHAPE.fullmatch(v):
        raise ValueError(f"date must be YYYY-MM-DD. Got: {v!r}{example}")
    try:
        return datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"date {v!r} does not exist in the calendar") from None


class AyanamsaType(str, Enum):
    LAHIRI = "lahiri"
    KP = "kp"
    RAMAN = "raman"
    TROPICAL = "tropical"


class HouseSystem(str, Enum):
    PLACIDUS = "placidus"
    KOCH = "koch"
    EQUAL = "equal"
    WHOLE_SIGN = "whole_sign"


class ResponseFormat(str, Enum):
    MARKDOWN = "markdown"
    JSON = "json"


class BirthData(BaseModel):
    """Birth data for a single person."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )

    date: str = Field(
        ...,
        description="Birth date YYYY-MM-DD.",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    time: str | None = Field(
        default=None,
        description=(
            "Birth time HH:MM (24h). Omit if unknown: a sunrise chart is used and "
            "birth_time_provided=false. '00:00' is read as midnight, not as unknown."
        ),
        pattern=r"^\d{2}:\d{2}$",
    )
    lat: float = Field(
        ...,
        description="Latitude in decimal degrees, north positive.",
        ge=-90.0,
        le=90.0,
    )
    lon: float = Field(
        ...,
        description="Longitude in decimal degrees, east positive.",
        ge=-180.0,
        le=180.0,
    )
    person_name: str = Field(
        default="Chart",
        description="Name, used in labels only.",
    )
    timezone: str = Field(
        default="Asia/Kolkata",
        description=(
            "IANA timezone of the birth place, e.g. 'America/New_York'. "
            "Default: Asia/Kolkata"
        ),
    )
    ayanamsa: AyanamsaType = Field(
        default=AyanamsaType.LAHIRI,
        description=(
            "Zodiac: lahiri (default, usual for Vedic), kp or raman are sidereal; "
            "tropical is Western."
        ),
    )

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        parsed = _parse_date(v, ". Example: '1985-11-12'")
        parsed_d = parsed.date()
        if parsed_d.year < 1800:
            raise ValueError(f"date year must be 1800 or later. Got: {parsed_d.year}")
        latest = date.today() + timedelta(days=365)
        if parsed_d > latest:
            raise ValueError(
                "date cannot be more than one year in the future relative to today"
            )
        return v

    @field_validator("time")
    @classmethod
    def validate_time(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            datetime.strptime(v, "%H:%M")
        except ValueError:
            raise ValueError(
                f"time must be HH:MM in 24-hour format. Got: {v!r}. "
                "Example: '06:45', '14:30'"
            ) from None
        return v

    def to_api_dict(self) -> dict[str, Any]:
        """Convert to the dict format the Asterwise API expects."""
        payload: dict[str, Any] = {
            "name": self.person_name,
            "date": self.date,
            "latitude": self.lat,
            "longitude": self.lon,
            "timezone": self.timezone,
            "ayanamsa": self.ayanamsa.value,
        }
        if self.time is not None:
            payload["time"] = self.time
        return payload


class NakshatraPerson(BaseModel):
    """A person known by nakshatra and pada, without birth details."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    nakshatra: str = Field(..., min_length=3, description="Janma nakshatra, e.g. 'Rohini'.")
    nakshatra_pada: int = Field(..., ge=1, le=4, description="Its pada.")
    person_name: str = Field(default="Chart", description="Name, used in labels only.")

    def to_api_dict(self) -> dict[str, Any]:
        return {"name": self.person_name, "nakshatra": self.nakshatra, "nakshatra_pada": self.nakshatra_pada}


# The two ways to give a person, as they stand in an input error (input_errors.py takes them out again).
BY_BIRTH, BY_NAKSHATRA = "birth_details", "by_nakshatra"


def _way(person: Any) -> str:
    """Which way a person was given, so that an error names only that way's fields."""
    if isinstance(person, NakshatraPerson):
        return BY_NAKSHATRA
    if isinstance(person, dict) and person.get("date") is None and any(
        person.get(k) is not None for k in ("nakshatra", "nakshatra_pada")
    ):
        return BY_NAKSHATRA
    return BY_BIRTH


def _without_empty_way(person: Any) -> Any:
    """An app may send every field and leave the unused way empty: ``{"nakshatra": "Rohini", ..., "date": null}``."""
    if not isinstance(person, dict):
        return person
    own, other = (NakshatraPerson, BirthData) if _way(person) == BY_NAKSHATRA else (BirthData, NakshatraPerson)
    return {k: v for k, v in person.items() if v is not None or k in own.model_fields or k not in other.model_fields}


def _any_of(schema: dict[str, Any]) -> None:
    """``oneOf`` as ``anyOf``: the word that every app which calls tools reads."""
    schema["anyOf"] = schema.pop("oneOf")


MatchPerson = Annotated[
    Union[Annotated[BirthData, Tag(BY_BIRTH)], Annotated[NakshatraPerson, Tag(BY_NAKSHATRA)]],
    Discriminator(_way),
    BeforeValidator(_without_empty_way),
    Field(
        description="Birth details, or nakshatra and pada when the birth time is not known.",
        json_schema_extra=_any_of,
    ),
]


class TimedBirthData(BirthData):
    """Birth data with an exact birth time."""

    # Their API endpoints reject a request without a time, so it is required
    # here instead of failing upstream as INTERNAL_ERROR.

    time: str = Field(
        ...,
        description=(
            "Birth time HH:MM (24h). Required: this tool has no sunrise fallback. "
            "'00:00' is read as midnight, not as unknown."
        ),
        pattern=r"^\d{2}:\d{2}$",
    )


class WesternBirthData(BaseModel):
    """Birth data for Western astrology tools (tropical zodiac)."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )

    date: str = Field(
        ...,
        description="Birth date YYYY-MM-DD.",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    time: str = Field(
        ...,
        description="Local birth time HH:MM (24h).",
        pattern=r"^\d{2}:\d{2}$",
    )
    lat: float = Field(..., ge=-90.0, le=90.0,
        description="Latitude in decimal degrees, north positive.")
    lon: float = Field(..., ge=-180.0, le=180.0,
        description="Longitude in decimal degrees, east positive.")
    person_name: str = Field(
        default="Chart",
        description="Name, used in labels only.",
    )
    timezone: str = Field(
        default="UTC",
        description=(
            "IANA timezone of the birth place, e.g. 'Europe/Rome'. Default: UTC"
        ),
    )
    house_system: HouseSystem = Field(
        default=HouseSystem.PLACIDUS,
        description=(
            "House system: placidus (default), koch, equal or whole_sign."
        ),
    )

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        parsed = _parse_date(v)
        if parsed.year < 1800:
            raise ValueError(f"date year must be 1800 or later.")
        return v

    @field_validator("time")
    @classmethod
    def validate_time(cls, v: str) -> str:
        try:
            datetime.strptime(v, "%H:%M")
        except ValueError:
            raise ValueError(
                f"time must be HH:MM in 24-hour format. Got: {v!r}"
            ) from None
        return v

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "name": self.person_name,
            "date": self.date,
            "time": self.time,
            "latitude": self.lat,
            "longitude": self.lon,
            "timezone": self.timezone,
            "house_system": self.house_system.value,
        }

    def to_api_dict_no_house(self) -> dict[str, Any]:
        """For endpoints that don't take house_system."""
        d = self.to_api_dict()
        d.pop("house_system", None)
        return d


class LocationInput(BaseModel):
    """For tools that need location but not birth time."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )

    date: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Date in YYYY-MM-DD format",
    )
    lat: float = Field(
        ...,
        ge=-90.0,
        le=90.0,
        description="Latitude in decimal degrees",
    )
    lon: float = Field(
        ...,
        ge=-180.0,
        le=180.0,
        description="Longitude in decimal degrees",
    )
    timezone: str = Field(
        default="Asia/Kolkata",
        description="IANA timezone for the location.",
    )
    response_format: ResponseFormat = Field(
        default=ResponseFormat.MARKDOWN, description="Answer format: readable text or structured data."
    )

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        _parse_date(v)
        return v


class PanchangaCalendarInput(BaseModel):
    """Monthly Panchanga calendar parameters."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )

    year: int = Field(..., ge=1900, le=2100, description="Calendar year, 1900-2100.")
    month: int = Field(..., ge=1, le=12, description="Month number 1-12.")
    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees, north positive.")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees, east positive.")
    timezone: str = Field(
        default="Asia/Kolkata",
        description="IANA timezone of the location, e.g. 'America/New_York'. Default: Asia/Kolkata.",
    )
    ayanamsa: AyanamsaType = Field(default=AyanamsaType.LAHIRI, description="Ayanamsa for nakshatra and yoga.")
    response_format: ResponseFormat = Field(
        default=ResponseFormat.MARKDOWN, description="Answer format: readable text or structured data."
    )


class MuhurtaActivity(str, Enum):
    MARRIAGE = "marriage"
    GRIHA_PRAVESH = "griha_pravesh"
    BUSINESS = "business"
    TRAVEL = "travel"
    NAMING_CEREMONY = "naming_ceremony"
    VEHICLE_PURCHASE = "vehicle_purchase"
    PROPERTY_PURCHASE = "property_purchase"
    MUNDAN = "mundan"
    ANNAPRASHAN = "annaprashan"
    UPANAYANA = "upanayana"
    VIDYARAMBHA = "vidyarambha"


class MuhurtaParticipantInput(BaseModel):
    """A person the chosen time should suit; their Tarabala and Chandrabala are checked."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    label: str | None = Field(default=None, description="Name shown in the output, e.g. 'Person 1'.")
    nakshatra: str | None = Field(
        default=None, description="Janma nakshatra name, e.g. 'Rohini'. Or give the birth fields instead."
    )
    moon_rashi: str | None = Field(
        default=None, description="Janma rashi (Moon sign), e.g. 'Vrishabha' or 'Taurus'. Optional with nakshatra."
    )
    birth_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$", description="Birth date YYYY-MM-DD.")
    birth_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$", description="Birth time HH:MM (24h).")
    birth_lat: float | None = Field(default=None, ge=-90.0, le=90.0, description="Birth latitude.")
    birth_lon: float | None = Field(default=None, ge=-180.0, le=180.0, description="Birth longitude.")
    birth_timezone: str | None = Field(default=None, description="IANA timezone of the birth place.")

    def to_api_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.label:
            out["label"] = self.label
        if self.nakshatra:
            out["nakshatra"] = self.nakshatra
            if self.moon_rashi:
                out["moon_rashi"] = self.moon_rashi
            return out
        out.update({
            "birth_date": self.birth_date,
            "birth_time": self.birth_time,
            "birth_latitude": self.birth_lat,
            "birth_longitude": self.birth_lon,
            "birth_timezone": self.birth_timezone,
        })
        return out


class MuhurtaInput(BaseModel):
    """Muhurta search parameters."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    activity: MuhurtaActivity = Field(..., description="Activity to find a muhurta for.")
    from_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Start of the search, YYYY-MM-DD (inclusive).")
    to_date: str = Field(
        ..., pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="End of the search, YYYY-MM-DD (inclusive), at most 366 days after from_date.",
    )
    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees, north positive.")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees, east positive.")
    timezone: str = Field(default="Asia/Kolkata", description="IANA timezone of the location.")
    ayanamsa: AyanamsaType = Field(default=AyanamsaType.LAHIRI, description="Ayanamsa for nakshatra and lagna.")
    top_n: int = Field(default=5, ge=1, le=50, description="Number of windows to return (1-50).")
    max_windows_per_day: int = Field(
        default=1, ge=1, le=10, description="At most this many windows per day, so results spread across dates."
    )
    participants: list[MuhurtaParticipantInput] | None = Field(
        default=None,
        max_length=2,
        description="Up to two people; adds Tarabala and Chandrabala (Naidhana or the 8th-house Moon rule a moment out).",
    )
    response_format: ResponseFormat = Field(
        default=ResponseFormat.MARKDOWN, description="Answer format: readable text or structured data."
    )

    def to_api_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "event_type": self.activity.value,
            "from_date": self.from_date,
            "to_date": self.to_date,
            "latitude": self.lat,
            "longitude": self.lon,
            "timezone": self.timezone,
            "ayanamsa": self.ayanamsa.value,
            "top_n": self.top_n,
            "max_windows_per_day": self.max_windows_per_day,
        }
        if self.participants:
            body["participants"] = [p.to_api_dict() for p in self.participants]
        return body


class PrashnaInput(BaseModel):
    """Prashna (horary) query parameters."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        validate_assignment=True,
        extra="forbid",
    )

    question: str = Field(
        ...,
        min_length=1,
        description=(
            "Topic of the question, one word of: self, wealth, siblings, property, children, "
            "health, marriage, death, travel, career, gains, loss."
        ),
    )
    date: str = Field(
        ...,
        description="Date the question was asked, YYYY-MM-DD, local to `timezone`.",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    time: str = Field(
        ...,
        description="Time the question was asked, HH:MM (24h), local to `timezone`.",
        pattern=r"^\d{2}:\d{2}$",
    )
    timezone: str = Field(
        default="Asia/Kolkata",
        description="IANA timezone of date and time, e.g. 'Asia/Kolkata', 'Europe/London'. Default: Asia/Kolkata",
    )
    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude where the question was asked, north positive.")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude where the question was asked, east positive.")
    ayanamsa: AyanamsaType = Field(default=AyanamsaType.LAHIRI, description="Ayanamsa for the chart.")
    response_format: ResponseFormat = Field(
        default=ResponseFormat.MARKDOWN, description="Answer format: readable text or structured data."
    )

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        _parse_date(v)
        return v

    @field_validator("time")
    @classmethod
    def validate_time(cls, v: str) -> str:
        try:
            datetime.strptime(v, "%H:%M")
        except ValueError:
            raise ValueError(f"time must be HH:MM format (24h). Got: {v!r}") from None
        return v


class DivisionalChartType(str, Enum):
    D1 = "D1"
    D2 = "D2"
    D3 = "D3"
    D4 = "D4"
    D7 = "D7"
    D9 = "D9"
    D10 = "D10"
    D12 = "D12"
    D16 = "D16"
    D20 = "D20"
    D24 = "D24"
    D27 = "D27"
    D30 = "D30"
    D40 = "D40"
    D45 = "D45"
    D60 = "D60"


class HoroscopePeriod(str, Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    YEARLY = "yearly"


def birth_dict(b: BirthData) -> dict[str, Any]:
    """Serialize BirthData for JSON request bodies."""
    return b.to_api_dict()


def prashna_dict(p: PrashnaInput) -> dict[str, Any]:
    """Serialize PrashnaInput for the API (BirthInput-style location + question)."""
    # Until 2026-10-06 date and time were validated here but never sent, so the
    # API cast every chart for the current moment.
    return {
        "latitude": p.lat,
        "longitude": p.lon,
        "question": p.question,
        "target_date": p.date,
        "target_time": p.time,
        "target_timezone": p.timezone,
        "ayanamsa": p.ayanamsa.value,
    }
