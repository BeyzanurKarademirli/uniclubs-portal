from datetime import datetime

from pydantic import BaseModel


class BadgeOut(BaseModel):
    code: str
    name: str
    description: str
    icon: str
    awarded_at: datetime
