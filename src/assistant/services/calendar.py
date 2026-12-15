"""Calendar service: recurring events, exceptions, DST safety, and clash hints."""

from __future__ import annotations

import calendar
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from assistant.db.repositories import AssistantRepository, MergeOutcome
from assistant.services.hooks import EventHookBus


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unknown IANA timezone: '{name}'") from exc


def _aware(dt: datetime, tz_name: str = "UTC") -> datetime:
    if dt.tzinfo is not None:
        return dt
    return dt.replace(tzinfo=_tz(tz_name))


def _advance_date(d: Any, freq: str, interval: int) -> Any:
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
    raise ValueError(f"Unsupported recurrence frequency: '{freq}'")


class CalendarService:
    """Transport-agnostic calendar operations with recurrence & clash detection."""

    def __init__(self, repo: AssistantRepository, hooks: EventHookBus | None = None) -> None:
        self._repo = repo
        self._hooks = hooks

    async def create(
        self,
        *,
        title: str,
        description: str = "",
        timezone_name: str = "UTC",
        start_at: datetime,
        end_at: datetime,
        recurrence: dict[str, Any] | None = None,
        exdates: list[str] | None = None,
        overrides: dict[str, dict[str, Any]] | None = None,
    ) -> tuple[dict[str, Any], list[str]]:
        _tz(timezone_name)
        s = _aware(start_at, timezone_name)
        e = _aware(end_at, timezone_name)
        if e < s:
            raise ValueError("Event end_at must not precede start_at.")

        clashes = await self.find_clashes(s, e)
        created = await self._repo.create_event(
            title=title,
            description=description,
            timezone_name=timezone_name,
            start_at=s,
            end_at=e,
            recurrence=recurrence,
            exdates=exdates,
            overrides=overrides,
            changed_by="api",
        )
        if self._hooks:
            await self._hooks.emit("event.created", {"id": created["id"], "title": created["title"]})
        return created, clashes

    async def get(self, event_id: str) -> dict[str, Any]:
        return await self._repo.get_event(event_id)

    async def update(
        self,
        event_id: str,
        *,
        expected_version: int,
        title: str | None = None,
        description: str | None = None,
        timezone_name: str | None = None,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        exdates: list[str] | None = None,
        overrides: dict[str, dict[str, Any]] | None = None,
        on_conflict: str = "auto_merge",
    ) -> tuple[MergeOutcome, list[str]]:
        if timezone_name is not None:
            _tz(timezone_name)
        res = await self._repo.update_event(
            event_id,
            expected_version=expected_version,
            title=title,
            description=description,
            timezone_name=timezone_name,
            start_at=start_at,
            end_at=end_at,
            exdates=exdates,
            overrides=overrides,
            on_conflict=on_conflict,
            changed_by="api",
        )
        s = datetime.fromisoformat(res.record["start_at"])
        e = datetime.fromisoformat(res.record["end_at"])
        clashes = await self.find_clashes(s, e, exclude_event_id=event_id)
        if self._hooks:
            await self._hooks.emit(
                "event.updated", {"id": res.record["id"], "version": res.record["version"]}
            )
        return res, clashes

    async def list_occurrences(
        self, *, range_start: datetime | None = None, range_end: datetime | None = None
    ) -> list[dict[str, Any]]:
        events = await self._repo.list_events()
        if range_start is None or range_end is None:
            return [
                {
                    "event_id": ev["id"],
                    "occurrence_key": datetime.fromisoformat(ev["start_at"])
                    .astimezone(_tz(ev["timezone"]))
                    .date()
                    .isoformat(),
                    "title": ev["title"],
                    "description": ev["description"],
                    "timezone": ev["timezone"],
                    "start_at": datetime.fromisoformat(ev["start_at"])
                    .astimezone(_tz(ev["timezone"]))
                    .isoformat(),
                    "end_at": datetime.fromisoformat(ev["end_at"])
                    .astimezone(_tz(ev["timezone"]))
                    .isoformat(),
                    "is_recurring": ev["recurrence"] is not None,
                    "is_override": False,
                }
                for ev in events
            ]

        win_start = _aware(range_start, "UTC").astimezone(timezone.utc)
        win_end = _aware(range_end, "UTC").astimezone(timezone.utc)
        out: list[dict[str, Any]] = []

        for ev in events:
            tz = _tz(ev["timezone"])
            local_start = datetime.fromisoformat(ev["start_at"]).astimezone(tz)
            local_end = datetime.fromisoformat(ev["end_at"]).astimezone(tz)
            duration = local_end - local_start
            rec = ev["recurrence"]

            if rec is None:
                if local_end.astimezone(timezone.utc) >= win_start and local_start.astimezone(timezone.utc) <= win_end:
                    out.append(
                        {
                            "event_id": ev["id"],
                            "occurrence_key": local_start.date().isoformat(),
                            "title": ev["title"],
                            "description": ev["description"],
                            "timezone": ev["timezone"],
                            "start_at": local_start.isoformat(),
                            "end_at": local_end.isoformat(),
                            "is_recurring": False,
                            "is_override": False,
                        }
                    )
                continue

            exdates = set(ev.get("exdates", []))
            overrides = ev.get("overrides", {})
            until_utc = (
                _aware(datetime.fromisoformat(rec["until"]), ev["timezone"]).astimezone(timezone.utc)
                if rec.get("until")
                else None
            )
            cur_date = local_start.date()
            local_time = local_start.timetz().replace(tzinfo=None)
            count = 0
            max_count = int(rec.get("count") or 500)

            while count < max_count:
                # Recombine local date + wall-clock time in ZoneInfo so DST preserves local hour
                occ_start = datetime.combine(cur_date, local_time, tzinfo=tz)
                occ_end = occ_start + duration
                occ_utc = occ_start.astimezone(timezone.utc)

                if until_utc and occ_utc > until_utc:
                    break
                if occ_utc > win_end:
                    break

                occ_key = cur_date.isoformat()
                if occ_key not in exdates and occ_end.astimezone(timezone.utc) >= win_start:
                    ov = overrides.get(occ_key)
                    if ov:
                        ov_start = _aware(datetime.fromisoformat(ov["start_at"]), ev["timezone"]).astimezone(tz)
                        ov_end = _aware(datetime.fromisoformat(ov["end_at"]), ev["timezone"]).astimezone(tz)
                        out.append(
                            {
                                "event_id": ev["id"],
                                "occurrence_key": occ_key,
                                "title": ov.get("title", ev["title"]),
                                "description": ov.get("description", ev["description"]),
                                "timezone": ev["timezone"],
                                "start_at": ov_start.isoformat(),
                                "end_at": ov_end.isoformat(),
                                "is_recurring": True,
                                "is_override": True,
                            }
                        )
                    else:
                        out.append(
                            {
                                "event_id": ev["id"],
                                "occurrence_key": occ_key,
                                "title": ev["title"],
                                "description": ev["description"],
                                "timezone": ev["timezone"],
                                "start_at": occ_start.isoformat(),
                                "end_at": occ_end.isoformat(),
                                "is_recurring": True,
                                "is_override": False,
                            }
                        )
                count += 1
                cur_date = _advance_date(cur_date, rec["freq"], int(rec.get("interval", 1)))

        out.sort(key=lambda item: datetime.fromisoformat(item["start_at"]).astimezone(timezone.utc))
        return out

    async def find_clashes(
        self, start_at: datetime, end_at: datetime, *, exclude_event_id: str | None = None
    ) -> list[str]:
        s_utc = _aware(start_at, "UTC").astimezone(timezone.utc)
        e_utc = _aware(end_at, "UTC").astimezone(timezone.utc)
        occs = await self.list_occurrences(
            range_start=s_utc - timedelta(days=1),
            range_end=e_utc + timedelta(days=1),
        )
        clashes: list[str] = []
        for occ in occs:
            if exclude_event_id and occ["event_id"] == exclude_event_id:
                continue
            os_utc = datetime.fromisoformat(occ["start_at"]).astimezone(timezone.utc)
            oe_utc = datetime.fromisoformat(occ["end_at"]).astimezone(timezone.utc)
            if os_utc < e_utc and oe_utc > s_utc:
                clashes.append(f"{occ['event_id']}:{occ['title']}")
        return clashes
