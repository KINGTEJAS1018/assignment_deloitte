"""Milestone 3 transport-agnostic service layer."""

from assistant.services.calendar import CalendarService
from assistant.services.files import FileService, WorkspaceBoundary
from assistant.services.hooks import EventHookBus
from assistant.services.records import NoteService, TaskService

__all__ = [
    "CalendarService",
    "EventHookBus",
    "FileService",
    "NoteService",
    "TaskService",
    "WorkspaceBoundary",
]
