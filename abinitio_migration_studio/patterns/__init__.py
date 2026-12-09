"""Automatic pattern detection over parsed Ab Initio graphs."""

from .detector import (
    ALL_PATTERNS,
    ALWAYS_HELPERS,
    PATTERN_DESCRIPTIONS,
    PATTERN_HELPERS,
    PatternDetection,
    detect_patterns,
)

__all__ = [
    "ALL_PATTERNS",
    "ALWAYS_HELPERS",
    "PATTERN_DESCRIPTIONS",
    "PATTERN_HELPERS",
    "PatternDetection",
    "detect_patterns",
]
