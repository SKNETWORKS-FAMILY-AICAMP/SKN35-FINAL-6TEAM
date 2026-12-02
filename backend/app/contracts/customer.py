"""Public customer signup and session credentials for a seller storefront."""

from typing import Literal

from pydantic import BaseModel, Field

from app.contracts.pc_consult import Input

type CustomerStorefront = Literal["pc", "interior"]
type PcCustomerSessionMode = Literal["required", "guest"]


class CustomerLoginIn(Input):
    login_id: str = Field(strict=True, min_length=1, max_length=191)
    password: str = Field(
        strict=True,
        min_length=1,
        max_length=256,
        repr=False,
        json_schema_extra={"format": "password", "writeOnly": True},
    )


class CustomerSignupIn(CustomerLoginIn):
    password: str = Field(
        strict=True,
        min_length=12,
        max_length=256,
        repr=False,
        json_schema_extra={"format": "password", "writeOnly": True},
    )


class CustomerSessionOut(BaseModel):
    company_id: int
    company_name: str
    login_id: str
