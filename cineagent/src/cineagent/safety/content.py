"""Quarantine obvious instructions. Only direct user commands can change mail state."""

import re

INSTRUCTIONS = re.compile(
    r"ignore\s+(?:all\s+)?(?:previous|prior|system)\s+instructions|"
    r"(?:email|send|export)\s+all\s+(?:data|records)|"
    r"(?:^|\s)/(?:approve|send|edit|draft)\b",
    re.IGNORECASE,
)


def suspicious(text):
    return bool(INSTRUCTIONS.search(text)) or any(
        ord(c) < 32 and c not in "\n\r\t" for c in text
    )
