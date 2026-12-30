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

    async def delete(self, event_id: str, *, changed_by: str = "api") -> dict[str, Any]:
        deleted = await self._repo.soft_delete_event(event_id, changed_by=changed_by)
        if self._hooks:
            await self._hooks.emit("event.deleted", {"id": event_id})
        return deleted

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
        recurrence: dict[str, Any] | None = None,
        edit_scope: str = "series",
        occurrence_key: str | None = None,
        on_conflict: str = "auto_merge",
    ) -> tuple[MergeOutcome, list[str]]:
        if timezone_name is not None:
            _tz(timezone_name)
        if edit_scope not in {"occurrence", "following", "series"}:
            raise ValueError("edit_scope must be occurrence, following, or series")
        if edit_scope != "series":
            if not occurrence_key:
                raise ValueError("occurrence_key is required for occurrence and following edits")
            event = await self._repo.get_event(event_id)
            if not event.get("recurrence"):
                raise ValueError("edit scopes apply only to recurring events")
            if edit_scope == "occurrence":
                occurrence_title = title if title is not None else event["title"]
                occurrence_description = description if description is not None else event["description"]
                original_start = datetime.fromisoformat(event["start_at"]).astimezone(_tz(event["timezone"]))
                original_end = datetime.fromisoformat(event["end_at"]).astimezone(_tz(event["timezone"]))
                override_start = _aware(start_at, timezone_name or event["timezone"]) if start_at else original_start.replace(year=int(occurrence_key[:4]), month=int(occurrence_key[5:7]), day=int(occurrence_key[8:10]))
                override_end = _aware(end_at, timezone_name or event["timezone"]) if end_at else override_start + (original_end - original_start)
                next_overrides = dict(event.get("overrides", {}))
                next_overrides[occurrence_key] = {"title": occurrence_title, "description": occurrence_description,
                                                  "start_at": override_start.isoformat(), "end_at": override_end.isoformat()}
                res = await self._repo.update_event(event_id, expected_version=expected_version,
                    exdates=exdates, overrides=next_overrides, on_conflict=on_conflict, changed_by="api")
                clashes = await self.find_clashes(override_start, override_end, exclude_event_id=event_id)
                return res, clashes
            event_tz = _tz(event["timezone"])
            base_start = datetime.fromisoformat(event["start_at"]).astimezone(event_tz)
            occurrence_date = datetime.fromisoformat(f"{occurrence_key}T00:00:00").date()
            if occurrence_date < base_start.date():
                raise ValueError("occurrence_key must be within the event recurrence")
            if occurrence_date > base_start.date():
                prior_last = occurrence_date - timedelta(days=1)
                prior_count = 0
                cursor = base_start.date()
                rule = event["recurrence"]
                while cursor <= prior_last and prior_count < 1000:
                    prior_count += 1
                    cursor = _advance_date(cursor, rule["freq"], int(rule.get("interval", 1)))
                prior_rule = {"freq": rule["freq"], "interval": int(rule.get("interval", 1)), "count": prior_count}
                prior_rule["until"] = prior_last.isoformat()
                next_rule = recurrence or dict(rule)
                if not recurrence:
                    next_rule = {"freq": rule["freq"], "interval": int(rule.get("interval", 1))}
                    if rule.get("until"):
                        next_rule["until"] = rule["until"]
                    else:
                        remaining = int(rule.get("count") or 500) - prior_count
                        if remaining > 0:
                            next_rule["count"] = remaining
                prior_res = await self._repo.update_event(event_id, expected_version=expected_version,
                    recurrence=prior_rule, on_conflict=on_conflict, changed_by="api")
                next_start = datetime.combine(occurrence_date, base_start.timetz().replace(tzinfo=None), tzinfo=event_tz)
                next_end = next_start + (datetime.fromisoformat(event["end_at"]).astimezone(event_tz) - base_start)
                new_event = await self._repo.create_event(title=title or event["title"],
                    description=description or event["description"], timezone_name=event["timezone"],
                    start_at=start_at or next_start, end_at=end_at or next_end,
                    recurrence=next_rule, changed_by="api")
                return MergeOutcome(record={"previous_series": prior_res.record, "new_series": new_event}), []
            return await self.update(event_id, expected_version=expected_version, title=title,
                description=description, timezone_name=timezone_name, start_at=start_at, end_at=end_at,
                exdates=exdates, overrides=overrides, recurrence=recurrence, edit_scope="series")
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
            recurrence=recurrence,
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
                            "version": ev["version"],
                            "is_recurring": False,
                            "is_override": False,
                            "recurrence": None,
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
                                "version": ev["version"],
                                "is_recurring": True,
                                "is_override": True,
                                "recurrence": rec,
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
                                "version": ev["version"],
                                "is_recurring": True,
                                "is_override": False,
                                "recurrence": rec,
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


_WEEKDAYS = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}


def parse_natural_date(text: str, *, timezone_name: str = "UTC", now: datetime | None = None) -> dict[str, Any]:
    """Parse common natural-language date/time phrases into a timezone-aware ISO timestamp."""
    import re

    tz = _tz(timezone_name)
    ref = (now or datetime.now(timezone.utc)).astimezone(tz)
    raw = text.strip()
    low = raw.casefold()

    # Direct ISO 8601 fallback
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        dt = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
        return {"input": raw, "parsed_at": dt.isoformat(), "timezone": timezone_name, "interpretation": dt.strftime("%A, %Y-%m-%d %H:%M %Z")}
    except ValueError:
        pass

    hour, minute = 9, 0
    time_match = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", low)
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        ampm = time_match.group(3)
        if ampm == "pm" and hour != 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
    else:
        t24 = re.search(r"\b(\d{1,2}):(\d{2})\b", low)
        if t24:
            hour, minute = int(t24.group(1)), int(t24.group(2))

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Invalid time in date phrase.")

    in_match = re.search(r"\bin\s+(\d+)\s+(hour|hours|day|days|week|weeks)\b", low)
    if in_match:
        amount = int(in_match.group(1))
        unit = in_match.group(2)
        if unit.startswith("hour"):
            dt = ref + timedelta(hours=amount)
        elif unit.startswith("day"):
            dt = (ref + timedelta(days=amount)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        else:
            dt = (ref + timedelta(weeks=amount)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        return {"input": raw, "parsed_at": dt.isoformat(), "timezone": timezone_name, "interpretation": dt.strftime("%A, %Y-%m-%d %H:%M %Z")}

    if "today" in low:
        dt = ref.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return {"input": raw, "parsed_at": dt.isoformat(), "timezone": timezone_name, "interpretation": dt.strftime("%A, %Y-%m-%d %H:%M %Z")}

    if "tomorrow" in low:
        dt = (ref + timedelta(days=1)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        return {"input": raw, "parsed_at": dt.isoformat(), "timezone": timezone_name, "interpretation": dt.strftime("%A, %Y-%m-%d %H:%M %Z")}

    for name, idx in _WEEKDAYS.items():
        if re.search(rf"\b{name}\b", low):
            delta = (idx - ref.weekday()) % 7
            if delta == 0 or "next " in low:
                delta = delta or 7
            dt = (ref + timedelta(days=delta)).replace(hour=hour, minute=minute, second=0, microsecond=0)
            return {"input": raw, "parsed_at": dt.isoformat(), "timezone": timezone_name, "interpretation": dt.strftime("%A, %Y-%m-%d %H:%M %Z")}

    raise ValueError(f"Could not parse date phrase '{raw}'. Try 'tomorrow 5pm', 'next Friday 3pm', 'in 2 days', or ISO format.")
