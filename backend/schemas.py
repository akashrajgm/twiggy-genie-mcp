from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]


def normalize_allergens(values: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in values:
        val = item.strip().lower()
        if val and val not in seen:
            seen.add(val)
            cleaned.append(val)
    return cleaned


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=30)
    city: str = Field(default="Bengaluru", min_length=1, max_length=64)
    budget: int = Field(default=500, ge=0, le=100000)

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens([item[:64] for item in v])


class EvalTokenResponse(BaseModel):
    token: str


class SignupRequest(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=6, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    city: str = "Bengaluru"
    address: str | None = None
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=500, ge=0, le=100000)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        val = v.strip().lower()
        if "@" not in val:
            raise ValueError("A valid email address is required.")
        return val

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        val = v.strip()
        if not val:
            raise ValueError("Name cannot be blank.")
        return val

    @field_validator("address")
    @classmethod
    def clean_address(cls, v: str | None) -> str | None:
        if v is None:
            return None
        val = v.strip()
        if not val:
            raise ValueError("Address cannot be blank.")
        return val

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens([item[:64] for item in v])


class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    city: str | None = None
    address: str | None = None
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, ge=0, le=100000)

    @field_validator("name", "address")
    @classmethod
    def clean_non_blank(cls, v: str | None) -> str | None:
        if v is None:
            return None
        val = v.strip()
        if not val:
            raise ValueError("Field cannot be blank.")
        return val

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, v: list[str] | None) -> list[str] | None:
        return normalize_allergens([item[:64] for item in v]) if v is not None else None


class UserProfileResponse(BaseModel):
    id: str
    email: str
    name: str
    city: str
    address: str
    diet: DietType
    allergens: list[str]
    budget: int


class AuthResponse(BaseModel):
    token: str
    user: UserProfileResponse


class AddToCartRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart: bool = False


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=128)
    reconfirmed: bool = False


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def clean_message(cls, v: str) -> str:
        val = v.strip()
        if not val:
            raise ValueError("Message cannot be blank.")
        return val

