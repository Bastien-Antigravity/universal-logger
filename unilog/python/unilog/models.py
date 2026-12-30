#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Data models, enumerations, and type definitions representing canonical 12-level
UniLog severities (DEBUG=1 through CRITICAL=11).
Boundary Failure Policy: Fail-Fast raising ValueError on unrecognized or
non-canonical log level strings (e.g., "WARN", "FATAL", "").

DATA FLOW:
1. Input: Domain log level definitions or canonical string level names.
2. Logic: Validates strictly against canonical LogLevel enum members matching Go logger_models.Level.
3. Output: Typed LogLevel IntEnum values consumed by the UniLog facade and tests.

KEY PARAMETERS:
- LogLevel: Enumeration of canonical log levels (DEBUG=1 through CRITICAL=11).
=============================================================================
"""

from enum import IntEnum as enumIntEnum

# -----------------------------------------------------------------------------------------------


class LogLevel(enumIntEnum):
    """
    Canonical LogLevel constants matching Go flexible-logger/src/models/level.go.
    """

    DEBUG = 1
    STREAM = 2
    INFO = 3
    LOGON = 4
    LOGOUT = 5
    TRADE = 6
    SCHEDULE = 7
    REPORT = 8
    WARNING = 9
    ERROR = 10
    CRITICAL = 11

    # -----------------------------------------------------------------------------------------------

    @classmethod
    def from_str(cls, s: str) -> "LogLevel":
        """Strictly resolves a canonical log level name; raises ValueError on aliases or blanks."""
        if not isinstance(s, str):
            raise ValueError(f"Invalid canonical UniLog level (expected str): {s!r}")
        normalized = s.strip().upper()
        member = cls.__members__.get(normalized)
        if member is None:
            raise ValueError(f"Invalid canonical UniLog level: {s!r}")
        return member
