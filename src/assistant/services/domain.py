"""Isolated, transport-agnostic domain services for Tasks, Notes, and Calendar."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from assistant.core.models import CalendarEvent, Note, Task, TaskStatus, ensure_tz_aware
from assistant.data.repositories import AssistantStore, MergeResult, SearchHit
from assistant.services.hooks import EventHookBus


@dataclass(frozen=True)
class EventOccurrence:
    """Single materialized occurrence of an event (one-off or recurring)."""

    event_id: str
    occurrence_key: str
    title: str
    description: str
    timezone: str
    start_at: datetime
    end_at: datetime
    is_recurring: bool
    is_override: bool = False


def _advance_local_date(d: Any, freq: str, interval: int) -> Any:
    if freq == "daily":
        return d + timedelta(days=interval)
    if freq == "weekly":
        return d + timedelta(weeks=interval)
    if freq == "monthly":
        month_idx = (d.month - 1) + interval
        year = d.year + month_idx // 12
        month = (month_idx % 12) + 1
        last_day = calendar.monthrange(year, month)[1]
        return d.replace(year=year, month=month, day=min(d.day, last_day))
    raise ValueError(f"Unsupported recurrence frequency: {freq}")


class TaskService:
    def __init__(self, store: AssistantStore, hooks: EventHookBus | None = None) -> None:
        self._store = store
        self._hooks = hooks

    def create(self, task: Task, *, changed_by: str = "api") -> Task:
        created = self._store.create_task(task, changed_by=changed_by)
        if self._hooks:
            self._hooks.emit("task.created", {"id": created.id, "title": created.title})
        return created

    def get(self, task_id: str) -> Task:
        return self._store.get_task(task_id)

    def list(self, *, status: TaskStatus | None = None) -> list[Task]:
        return self._store.list_tasks(status=status)

    def update(
        self,
        task_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        description: str | None = None,
        status: TaskStatus | None = None,
        priority: int | None = None,
        due_at: datetime | None = None,
        changed_by: str = "api",
        on_conflict: str = "auto_merge",
    ) -> MergeResult:
        res = self._store.update_task(
            task_id,
            expected_version=expected_version,
            title=title,
            description=description,
            status=status,
            priority=priority,
            due_at=due_at,
            changed_by=changed_by,
            on_conflict=on_conflict,
        )
        if self._hooks:
            ev_name = (
                "task.completed"
                if res.record.status == TaskStatus.COMPLETED
                else "task.updated"
            )
            self._hooks.emit(
                ev_name,
                {"id": res.record.id, "version": res.record.version, "status": res.record.status.value},
            )
        return res

    def delete(self, task_id: str, *, changed_by: str = "api") -> Task:
        deleted = self._store.soft_delete_task(task_id, changed_by=changed_by)
        if self._hooks:
            self._hooks.emit("task.deleted", {"id": deleted.id})
        return deleted


class NoteService:
    def __init__(self, store: AssistantStore) -> None:
        self._store = store

    def create(self, note: Note, *, changed_by: str = "api") -> Note:
        return self._store.create_note(note, changed_by=changed_by)

    def get(self, note_id: str) -> Note:
        return self._store.get_note(note_id)

    def list(self) -> list[Note]:
        return self._store.list_notes()

    def update(
        self,
        note_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        content: str | None = None,
        tags: list[str] | None = None,
        changed_by: str = "api",
        on_conflict: str = "auto_merge",
    ) -> MergeResult:
        return self._store.update_note(
            note_id,
            expected_version=expected_version,
            title=title,
            content=content,
            tags=tags,
            changed_by=changed_by,
            on_conflict=on_conflict,
        )

    def delete(self, note_id: str, *, changed_by: str = "api") -> Note:
        return self._store.soft_delete_note(note_id, changed_by=changed_by)

    def restore(self, note_id: str, *, changed_by: str = "api") -> Note:
        return self._store.restore_note(note_id, changed_by=changed_by)

    def search(self, query: str, *, limit: int = 20) -> list[SearchHit]:
        return self._store.search(query, limit=limit)


class CalendarService:
    def __init__(self, store: AssistantStore, hooks: EventHookBus | None = None) -> None:
        self._store = store
        self._hooks = hooks

    def create(self, event: CalendarEvent, *, changed_by: str = "api") -> tuple[CalendarEvent, list[str]]:
        clashes = self.find_clashes(event.start_at, event.end_at, exclude_event_id=event.id)
        created = self._store.create_event(event, changed_by=changed_by)
        if self._hooks:
            self._hooks.emit("event.created", {"id": created.id, "title": created.title})
        return created, clashes

    def get(self, event_id: str) -> CalendarEvent:
        return self._store.get_event(event_id)

    def update(
        self,
        event_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        description: str | None = None,
        timezone: str | None = None,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        exdates: list[str] | None = None,
        overrides: dict[str, dict[str, Any]] | None = None,
        changed_by: str = "api",
        on_conflict: str = "auto_merge",
    ) -> tuple[MergeResult, list[str]]:
        res = self._store.update_event(
            event_id,
            expected_version=expected_version,
            title=title,
            description=description,
            timezone=timezone,
            start_at=start_at,
            end_at=end_at,
            exdates=exdates,
            overrides=overrides,
            changed_by=changed_by,
            on_conflict=on_conflict,
        )
        clashes = self.find_clashes(
            res.record.start_at, res.record.end_at, exclude_event_id=res.record.id
        )
        if self._hooks:
            self._hooks.emit(
                "event.updated",
                {"id": res.record.id, "version": res.record.version},
            )
        return res, clashes

    def delete(self, event_id: str, *, changed_by: str = "api") -> CalendarEvent:
        deleted = self._store.soft_delete_event(event_id, changed_by=changed_by)
        if self._hooks:
            self._hooks.emit("event.deleted", {"id": deleted.id})
        return deleted

    def list_occurrences(
        self,
        *,
        range_start: datetime | None = None,
        range_end: datetime | None = None,
    ) -> list[EventOccurrence]:
        events = self._store.list_events()
        if range_start is None or range_end is None:
            return [
                EventOccurrence(
                    event_id=e.id,
                    occurrence_key=e.start_at.astimezone(ZoneInfo(e.timezone)).date().isoformat(),
                    title=e.title,
                    description=e.description,
                    timezone=e.timezone,
                    start_at=e.start_at.astimezone(ZoneInfo(e.timezone)),
                    end_at=e.end_at.astimezone(ZoneInfo(e.timezone)),
                    is_recurring=e.recurrence is not None,
                )
                for e in events
            ]

        win_start = ensure_tz_aware(range_start, "UTC").astimezone(UTC)
        win_end = ensure_tz_aware(range_end, "UTC").astimezone(UTC)
        occurrences: list[EventOccurrence] = []

        for event in events:
            tz = ZoneInfo(event.timezone)
            local_start = event.start_at.astimezone(tz)
            local_end = event.end_at.astimezone(tz)
            duration = local_end - local_start

            if event.recurrence is None:
                if event.end_at.astimezone(UTC) >= win_start and event.start_at.astimezone(UTC) <= win_end:
                    occurrences.append(
                        EventOccurrence(
                            event_id=event.id,
                            occurrence_key=local_start.date().isoformat(),
                            title=event.title,
                            description=event.description,
                            timezone=event.timezone,
                            start_at=local_start,
                            end_at=local_end,
                            is_recurring=False,
                        )
                    )
                continue

            rule = event.recurrence
            until_utc = ensure_tz_aware(rule.until, event.timezone).astimezone(UTC) if rule.until else None
            exdates = set(event.exdates)
            cur_date = local_start.date()
            local_time = local_start.timetz().replace(tzinfo=None)
            generated = 0

            while generated < (rule.count or 500):
                # Recombine local date + wall-clock time in IANA ZoneInfo (DST-safe!)
                occ_start = datetime.combine(cur_date, local_time, tzinfo=tz)
                occ_end = occ_start + duration
                occ_start_utc = occ_start.astimezone(UTC)

                if until_utc and occ_start_utc > until_utc:
                    break
                if occ_start_utc > win_end:
                    break

                occ_key = cur_date.isoformat()
                if occ_key not in exdates and occ_end.astimezone(UTC) >= win_start:
                    override = event.overrides.get(occ_key)
                    if override:
                        ov_start = ensure_tz_aware(
                            datetime.fromisoformat(override["start_at"]), event.timezone
                        ).astimezone(tz)
                        ov_end = ensure_tz_aware(
                            datetime.fromisoformat(override["end_at"]), event.timezone
                        ).astimezone(tz)
                        occurrences.append(
                            EventOccurrence(
                                event_id=event.id,
                                occurrence_key=occ_key,
                                title=override.get("title", event.title),
                                description=override.get("description", event.description),
                                timezone=event.timezone,
                                start_at=ov_start,
                                end_at=ov_end,
                                is_recurring=True,
                                is_override=True,
                            )
                        )
                    else:
                        occurrences.append(
                            EventOccurrence(
                                event_id=event.id,
                                occurrence_key=occ_key,
                                title=event.title,
                                description=event.description,
                                timezone=event.timezone,
                                start_at=occ_start,
                                end_at=occ_end,
                                is_recurring=True,
                            )
                        )

                generated += 1
                cur_date = _advance_local_date(cur_date, rule.freq, rule.interval)

        occurrences.sort(key=lambda o: o.start_at.astimezone(UTC))
        return occurrences

    def find_clashes(
        self,
        start_at: datetime,
        end_at: datetime,
        *,
        exclude_event_id: str | None = None,
    ) -> list[str]:
        s_utc = ensure_tz_aware(start_at, "UTC").astimezone(UTC)
        e_utc = ensure_tz_aware(end_at, "UTC").astimezone(UTC)
        occs = self.list_occurrences(
            range_start=s_utc - timedelta(days=1),
            range_end=e_utc + timedelta(days=1),
        )
        clashes: list[str] = []
        for occ in occs:
            if exclude_event_id and occ.event_id == exclude_event_id:
                continue
            if occ.start_at.astimezone(UTC) < e_utc and occ.end_at.astimezone(UTC) > s_utc:
                clashes.append(f"{occ.event_id}:{occ.title}")
        return clashes
