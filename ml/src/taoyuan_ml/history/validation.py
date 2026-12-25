"""Shared input validation for history-grid jobs, inputs and artifacts."""
from datetime import datetime, timezone
from pathlib import PurePosixPath
import re


def check_target(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('Target time must be timezone-aware.')
    value = value.astimezone(timezone.utc)
    if value.minute or value.second or value.microsecond:
        raise ValueError('Target time must be a whole hour.')
    return value


def check_name(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', value):
        raise ValueError('Invalid identifier.')
    return value


def check_digest(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('Expected a lowercase SHA-256 digest.')
    return value


def check_key(value: str) -> str:
    if (not isinstance(value, str) or len(value) > 512 or not value.endswith('.geojson')
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./-]*', value)
            or any(part in ('.', '..') for part in value.split('/'))
            or str(PurePosixPath(value)) != value):
        raise ValueError('Invalid immutable grid storage key.')
    return value
