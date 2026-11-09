"""Application exception hierarchy.

No FastAPI import here — the api layer catches AppError subclasses.
"""
from __future__ import annotations


class AppError(Exception):
    code: str
    http_status: int

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"[{code}]{f' {message}' if message else ''}")


class ValidationError(AppError):
    http_status = 422


class NotFoundError(AppError):
    http_status = 404


class ConflictError(AppError):
    http_status = 409


class LockedPeriodError(AppError):
    http_status = 409
