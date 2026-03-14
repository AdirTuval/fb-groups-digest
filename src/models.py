from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class ScrapingParams(BaseModel):
    scroll_iterations: int = 3
    scroll_delay_secs: float = 3.0
    scroll_pixels: int = 800
    page_load_wait_ms: int = 5000
    post_extract_wait_secs: float = 3.0


class ScoringParams(BaseModel):
    model: str = "claude-sonnet-4-6"
    batch_size: int = 15
    max_retries: int = 3
    max_tokens: int = 4096
    input_cost_per_million_tokens: float = 3.0
    output_cost_per_million_tokens: float = 15.0


class DigestParams(BaseModel):
    post_text_preview_chars: int = 250
    reasoning_preview_chars: int = 120


class TelegramParams(BaseModel):
    request_timeout_secs: float = 30.0


class Parameters(BaseModel):
    scraping: ScrapingParams = ScrapingParams()
    scoring: ScoringParams = ScoringParams()
    digest: DigestParams = DigestParams()
    telegram: TelegramParams = TelegramParams()

    @classmethod
    def from_yaml(cls, data: dict) -> Parameters:
        return cls(
            scraping=ScrapingParams(**data.get("scraping", {})),
            scoring=ScoringParams(**data.get("scoring", {})),
            digest=DigestParams(**data.get("digest", {})),
            telegram=TelegramParams(**data.get("telegram", {})),
        )


class Listing(BaseModel):
    group_name: str
    author: str
    text: str
    timestamp: Optional[str] = None
    post_url: str
    reaction_count: Optional[int] = None
    price_nis: Optional[int] = None
    rooms: Optional[float] = None
    location: Optional[str] = None
    contact_info: Optional[str] = None


class ScoredListing(Listing):
    score: int = Field(ge=0, le=10)
    reasoning: str
    matched_features: list[str] = Field(default_factory=list)
    extracted_details: dict = Field(default_factory=dict)
    is_seeking: bool = False


class DigestConfig(BaseModel):
    min_score: int = 6
    price_min: int = 0
    price_max: int = 999999
    min_rooms: float = 1
    max_rooms: float = 10
    preferred_locations: list[str] = Field(default_factory=list)
    acceptable_locations: list[str] = Field(default_factory=list)
    required_features: list[str] = Field(default_factory=list)
    preferred_features: list[str] = Field(default_factory=list)
    pets_allowed: bool = False
    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)

    @classmethod
    def from_yaml(cls, data: dict) -> DigestConfig:
        return cls(
            min_score=data.get("min_score", 6),
            price_min=data.get("price", {}).get("min") or 0,
            price_max=data.get("price", {}).get("max") or 999999,
            min_rooms=data.get("size", {}).get("min_rooms") or 1,
            max_rooms=data.get("size", {}).get("max_rooms") or 10,
            preferred_locations=data.get("locations", {}).get("preferred", []),
            acceptable_locations=data.get("locations", {}).get("acceptable", []),
            required_features=data.get("features", {}).get("required", []),
            preferred_features=data.get("features", {}).get("preferred", []),
            pets_allowed=data.get("features", {}).get("pets_allowed", False),
            include_keywords=data.get("include_keywords", []),
            exclude_keywords=data.get("exclude_keywords", []),
        )
