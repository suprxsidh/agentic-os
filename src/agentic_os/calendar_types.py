from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class CalendarEvent:
    title: str
    start: datetime
    end: datetime
    calendar_name: str
