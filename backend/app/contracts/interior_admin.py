"""Wire models for the authenticated furniture catalog session."""

from typing import Annotated

from pydantic import BaseModel, Field


class InteriorAdminSessionOut(BaseModel):
    company_id: int
    company_name: str
    catalog_item_count: Annotated[int, Field(ge=0)]
