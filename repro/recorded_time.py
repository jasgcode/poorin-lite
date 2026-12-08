"""Times the runner records and the dashboard compares, always with a UTC offset.

Artifact stores are shared across machines that may sit in different time zones, so every recorded
time names its offset and every comparison is between instants. A time recorded without an offset
is read as the reading machine's local time.
"""

from datetime import datetime


def now() -> datetime:
    """This moment in local time, with its UTC offset."""
    return datetime.now().astimezone()


def recorded_time(iso: str) -> datetime:
    """The instant an ISO-8601 time names; one without an offset is taken as local time."""
    return datetime.fromisoformat(iso).astimezone()


def file_time(timestamp: float) -> datetime:
    """A file timestamp (seconds since the epoch) in local time, with its UTC offset."""
    return datetime.fromtimestamp(timestamp).astimezone()
