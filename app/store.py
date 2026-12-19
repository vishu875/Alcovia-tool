"""Loads the JSON files, normalises their shape, and holds all mutable state.

The data is messy and we have to survive field-name differences, so every field
read goes through `pick()` with a list of aliases. Nothing is invented: a field
that is missing stays missing.
"""
import copy
import json
import os
import threading

from .dates import iso, parse_dt


def norm_id(x):
    return x.strip().upper() if isinstance(x, str) else None


def pick(rec, keys, default=None):
    for k in keys:
        if isinstance(rec, dict) and k in rec and rec[k] not in (None, ""):
            return rec[k]
    return default


def id_list(value):
    """A field that may be a single id, a list of ids, or a list of objects."""
    if value is None:
        return None
    if isinstance(value, (str, int)):
        value = [value]
    out = []
    for v in value if isinstance(value, list) else []:
        if isinstance(v, dict):
            v = pick(v, ("id", "student_id", "parent_id", "coach_id"))
        if isinstance(v, str) and v.strip():
            out.append(norm_id(v))
    return out


def _rows(raw, *wrapper_keys):
    """Accept [..], {"students": [..]}, or {"ST001": {..}} and return a list of dicts."""
    if isinstance(raw, dict):
        for k in wrapper_keys:
            if isinstance(raw.get(k), list):
                return raw[k]
        if len(raw) == 1 and isinstance(next(iter(raw.values())), list):
            return next(iter(raw.values()))
        return [dict(v, _key=k) for k, v in raw.items() if isinstance(v, dict)]
    return [r for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []


SESSION_DT_KEYS = ("datetime", "scheduled_at", "start_time", "start", "scheduled_for", "date_time")


class Store:
    def __init__(self, data_dir, log_path):
        self.data_dir = data_dir
        self.log_path = log_path
        self.lock = threading.RLock()
        self.reset()

    # ---------------------------------------------------------------- loading
    def _read(self, name):
        path = os.path.join(self.data_dir, name)
        if not os.path.exists(path):
            self.issues.append(f"{name} is missing")
            return []
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def _index(self, rows, id_keys, label):
        out = {}
        for r in rows:
            rid = norm_id(pick(r, id_keys + ("_key",)))
            if not rid:
                self.issues.append(f"{label}: record without id skipped")
            elif rid in out:
                self.issues.append(f"{label}: duplicate id {rid}; first record kept")
            else:
                out[rid] = r
        return out

    def reset(self):
        with self.lock:
            self.issues = []
            meta = self._read("meta.json")
            now_raw = pick(meta if isinstance(meta, dict) else {}, ("now", "current_datetime", "current_time", "current", "today"))
            self.now = parse_dt(now_raw)
            if self.now is None:
                raise SystemExit("meta.json has no readable 'now'; refusing to guess the date")

            self.students = self._index(_rows(self._read("students.json"), "students"), ("student_id", "id"), "students")
            self.parents = self._index(_rows(self._read("parents.json"), "parents"), ("parent_id", "id"), "parents")
            self.coaches = self._index(_rows(self._read("coaches.json"), "coaches"), ("coach_id", "id"), "coaches")

            self.roadmaps = {}
            for r in _rows(self._read("roadmaps.json"), "roadmaps"):
                sid = norm_id(pick(r, ("student_id", "_key", "id")))
                if sid in self.roadmaps:
                    self.issues.append(f"roadmaps: duplicate roadmap for {sid}; first kept")
                elif sid:
                    self.roadmaps[sid] = r

            self.sessions = self._index(_rows(self._read("sessions.json"), "sessions"), ("session_id", "id"), "sessions")

            self.progress = {}
            for r in _rows(self._read("progress_logs.json"), "progress_logs", "logs", "entries"):
                sid = norm_id(pick(r, ("student_id",)))
                if sid:
                    self.progress.setdefault(sid, []).append(r)

            self.faqs = _rows(self._read("faqs.json"), "faqs")
            self.tasks, self.feedback = [], []
            open(self.log_path, "w").close()

            # Work on private copies so reset() really restores the originals.
            self.sessions = copy.deepcopy(self.sessions)

    # ---------------------------------------------------------- session helpers
    @staticmethod
    def session_id(s):
        return norm_id(pick(s, ("session_id", "id", "_key")))

    @staticmethod
    def session_student(s):
        return norm_id(pick(s, ("student_id",)))

    @staticmethod
    def session_start(s):
        raw = pick(s, SESSION_DT_KEYS)
        if raw is None and "date" in s and "time" in s:
            raw = f"{s['date']} {s['time']}"
        elif raw is None:
            raw = pick(s, ("date",))
        return parse_dt(raw)

    @staticmethod
    def set_session_start(s, dt):
        for k in SESSION_DT_KEYS:
            if k in s:
                s[k] = iso(dt)
                return
        if "date" in s and "time" in s:
            local = dt.astimezone(parse_dt("2000-01-01T00:00:00+05:30").tzinfo)
            s["date"], s["time"] = local.strftime("%Y-%m-%d"), local.strftime("%H:%M")
        else:
            s["datetime"] = iso(dt)

    @staticmethod
    def session_state(s, now):
        """'cancelled' | 'completed' | 'upcoming' | 'past' | 'unknown'."""
        status = str(pick(s, ("status",), "")).strip().lower()
        if status in ("cancelled", "canceled"):
            return "cancelled"
        start = Store.session_start(s)
        if status in ("completed", "done", "held", "attended"):
            return "completed"
        if start is None:
            return "unknown"
        return "upcoming" if start > now else "past"

    # ------------------------------------------------------------------ actions
    def append_log(self, tool, caller, args, result):
        entry = {"at": iso(self.now), "tool": tool, "caller_id": caller["id"],
                 "role": caller["role"], "args": args, "result": result}
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
