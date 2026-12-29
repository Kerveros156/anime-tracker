"""Small error hierarchy shared by services, tools and API routes."""

from __future__ import annotations


class AppError(Exception):
    """An error with a stable code and a message that is safe to show users."""

    def __init__(self, message: str, *, code: str = "app_error", status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message, "error": self.message}


class ValidationError(AppError):
    def __init__(self, message: str):
        super().__init__(message, code="validation_error", status_code=422)


class NotFoundError(AppError):
    def __init__(self, message: str):
        super().__init__(message, code="not_found", status_code=404)


class DuplicateEntryError(AppError):
    def __init__(self, message: str, *, entry_id: int | None = None):
        super().__init__(message, code="duplicate_entry", status_code=409)
        self.entry_id = entry_id

    def detail(self) -> dict:
        data = super().detail()
        if self.entry_id is not None:
            data["entry_id"] = self.entry_id
        return data


class AniListError(AppError):
    def __init__(self, message: str, *, code: str = "anilist_error", status_code: int = 502):
        super().__init__(message, code=code, status_code=status_code)


class OllamaError(AppError):
    def __init__(self, message: str, *, code: str = "ollama_error", status_code: int = 503):
        super().__init__(message, code=code, status_code=status_code)

    def detail(self) -> dict:
        data = super().detail()
        data["hint"] = self.message
        return data


class EntryError(AppError):
    def __init__(self, message: str):
        super().__init__(message, code="entry_error", status_code=400)
