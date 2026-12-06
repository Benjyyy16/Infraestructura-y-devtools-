from typing import Any

from pydantic import BaseModel, Field, field_validator


class CromaStatusResponse(BaseModel):
    configured: bool
    enabled: bool
    provider: str = "croma"
    capabilities: list[str]


class CromaCompanyLookupRequest(BaseModel):
    document_number: str = Field(min_length=5, max_length=20)

    @field_validator("document_number")
    @classmethod
    def validate_document_number(cls, value: str) -> str:
        clean = "".join(character for character in value if character.isdigit())
        if len(clean) < 5:
            raise ValueError("document_number must contain at least five digits")
        return clean


class CromaCompanyLookupResponse(BaseModel):
    provider: str = "croma"
    source: str = "RUES"
    data: dict[str, Any]
