"""How a step of the window's work ends early: stopped by the user, or failed with a readable reason."""

from __future__ import annotations


class Cancelled(Exception):
    pass


class StepFailed(Exception):
    pass
