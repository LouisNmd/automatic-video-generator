"""A change a run cannot take now: what the server answers with a 409."""

from __future__ import annotations


class Refused(Exception):
    """With a French message that says why, and what to do. Nothing was written."""
