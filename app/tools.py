"""The eight tools. Schemas and descriptions are what GET /tools shows a model."""
import re
from datetime import timedelta

from . import access
from .access import redact, require_session, require_student, resolve_student
from .dates import IST, iso, parse_date, parse_dt
from .errors import ToolError
from .store import Store, norm_id, pick

# ---- policy knobs (documented in README) ----
DEFAULT_SESSION_MINUTES = 60
EARLIEST_HOUR, LATEST_HOUR = 7, 21       # IST start-time window for any session
FAQ_STALE_DAYS = 365
STOPWORDS = set("a an the is are was be to of for in on at and or my our i we can do does how what when where why "
                "me us it this that with about your you".split())

SID_PROP = {"type": "string", "description": "Student id, e.g. 'ST012'. Take it from list_students; never invent one."}


def _clean(text, field, max_len):
    if not isinstance(text, str) or not text.strip():
        raise ToolError("invalid_request", f"{field} must be a non-empty string.")
    text = "".join(ch for ch in text if ch == "\n" or ch >= " ").strip()
    if len(text) > max_len:
        raise ToolError("invalid_request", f"{field} is longer than {max_len} characters.")
    return text


def _tokens(text):
    return [w for w in re.findall(r"[a-z0-9]+", str(text).lower()) if w not in STOPWORDS]


# ------------------------------------------------------------------ read tools
def list_students(store, caller, a):
    name = a.get("name")
    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise ToolError("invalid_request", "name, if given, must be a non-empty string.")
    out = []
    for sid in access.accessible_students(store, caller):
        s = store.students[sid]
        if name and name.strip().lower() not in str(s.get("name", "")).lower():
            continue
        out.append({"student_id": sid, "name": s.get("name"), "grade": s.get("grade"),
                    "coach_id": norm_id(pick(s, ("coach_id", "coach", "assigned_coach")))})
    return {"students": out}


def get_roadmap(store, caller, a):
    sid = resolve_student(store, caller, a.get("student_id"))
    rm = store.roadmaps.get(sid)
    if rm is None:
        raise ToolError("not_found", f"No roadmap is on file for {sid}. Do not infer one.")
    return redact({k: v for k, v in rm.items() if k != "_key"}, caller) | {"student_id": sid}


def list_sessions(store, caller, a):
    sid = resolve_student(store, caller, a.get("student_id"))
    status = a.get("status")
    out, unreadable = [], 0
    for s in store.sessions.values():
        if store.session_student(s) != sid:
            continue
        state = store.session_state(s, store.now)
        if status == "upcoming" and state != "upcoming":
            continue
        if status == "past":
            if state == "unknown":
                unreadable += 1
                continue
            if state not in ("past", "completed", "cancelled") or (
                    state == "cancelled" and (store.session_start(s) is None or store.session_start(s) > store.now)):
                continue
        out.append(s)
    far = parse_dt("9999-12-31T00:00:00+05:30")
    out.sort(key=lambda s: store.session_start(s) or far, reverse=(status == "past"))
    data = {"student_id": sid, "sessions": [redact({k: v for k, v in s.items() if k != "_key"}, caller) for s in out]}
    if unreadable:
        data["warning"] = f"{unreadable} session(s) have an unreadable date and were left out of this filtered list."
    return data


def get_progress(store, caller, a):
    sid = resolve_student(store, caller, a.get("student_id"))
    lo = hi = None
    if a.get("from") is not None:
        lo = parse_date(a["from"])
        if lo is None:
            raise ToolError("invalid_request", "'from' is not a readable date. Use YYYY-MM-DD.")
    if a.get("to") is not None:
        hi = parse_date(a["to"])
        if hi is None:
            raise ToolError("invalid_request", "'to' is not a readable date. Use YYYY-MM-DD.")
    if lo and hi and lo > hi:
        raise ToolError("invalid_request", "'from' is after 'to'.")
    out, undated = [], 0
    for e in store.progress.get(sid, []):
        d = parse_date(pick(e, ("date", "logged_at", "timestamp", "created_at")))
        if d is None:
            undated += 1
            if lo or hi:
                continue
        elif (lo and d < lo) or (hi and d > hi):
            continue
        out.append((d, e))
    out.sort(key=lambda t: (t[0] is None, t[0]))
    data = {"student_id": sid, "entries": [redact({k: v for k, v in e.items() if k != "_key"}, caller) for _, e in out]}
    if undated:
        data["warning"] = (f"{undated} entr{'y has' if undated == 1 else 'ies have'} no readable date" +
                           (" and was excluded from the range." if (lo or hi) else "; shown last."))
    return data


def search_faqs(store, caller, a):
    q = _tokens(_clean(a.get("query"), "query", 300))
    if not q:
        raise ToolError("invalid_request", "query has no searchable words.")
    hits = []
    for f in store.faqs:
        aud = pick(f, ("audience", "roles", "for"))
        if aud:
            aud = [aud] if isinstance(aud, str) else aud
            if not any(x.lower() in (caller["role"], "all", "everyone") for x in aud if isinstance(x, str)):
                continue
        question = _tokens(pick(f, ("question", "q", "title"), ""))
        body = _tokens(" ".join(str(x) for x in (pick(f, ("answer", "a", "body"), ""), *(pick(f, ("tags", "keywords"), []) or []))))
        matched = [w for w in q if w in question or w in body]
        score = sum(2 if w in question else 1 for w in matched) / (2 * len(q))
        if len(matched) / len(q) >= 0.5 and score > 0:
            updated = parse_date(pick(f, ("last_updated", "updated_at", "updated")))
            item = {k: v for k, v in f.items() if k != "_key"}
            item["possibly_outdated"] = updated is None or (store.now.date() - updated).days > FAQ_STALE_DAYS
            hits.append((score, updated, item))
    hits.sort(key=lambda t: (-t[0], -(t[1].toordinal() if t[1] else 0)))
    if not hits:
        return {"matches": [], "message": "No FAQ answers this. Do not answer from memory; offer escalate_to_coach."}
    out = [h[2] for h in hits[:3]]
    data = {"matches": redact(out, caller)}
    if len(out) > 1:
        data["message"] = "Several entries matched. If they disagree, trust the one with the latest last_updated and say so."
    return data


# ---------------------------------------------------------------- action tools
def reschedule_session(store, caller, a):
    _, s = require_session(store, caller, a.get("session_id"))
    new = parse_dt(a.get("new_datetime"))
    if new is None:
        raise ToolError("invalid_request", "new_datetime is not readable. Use ISO 8601, e.g. 2026-12-22T16:00:00+05:30.")
    state = store.session_state(s, store.now)
    if state != "upcoming":
        raise ToolError("invalid_request", f"This session cannot be moved: it is {state}. Only upcoming sessions can be rescheduled.")
    if new <= store.now:
        raise ToolError("invalid_request", "new_datetime must be in the future.")
    local = new.astimezone(IST)
    if not (EARLIEST_HOUR <= local.hour < LATEST_HOUR):
        raise ToolError("invalid_request", f"Sessions must start between {EARLIEST_HOUR:02d}:00 and {LATEST_HOUR:02d}:00 IST.")
    old = store.session_start(s)
    sid = store.session_id(s)
    if old == new:
        return {"session": redact({k: v for k, v in s.items() if k != "_key"}, caller), "changed": False}

    # Reject double-booking for the student and for their coach.
    raw_len = pick(s, ("duration_minutes", "duration"))
    length = timedelta(minutes=int(raw_len) if isinstance(raw_len, (int, float)) and raw_len > 0 else DEFAULT_SESSION_MINUTES)
    coach = norm_id(pick(s, ("coach_id",))) or norm_id(pick(store.students[store.session_student(s)], ("coach_id", "coach")))
    for o in store.sessions.values():
        if store.session_id(o) == sid or store.session_state(o, store.now) != "upcoming":
            continue
        same_student = store.session_student(o) == store.session_student(s)
        same_coach = coach and (norm_id(pick(o, ("coach_id",))) == coach)
        o_start = store.session_start(o)
        if (same_student or same_coach) and o_start and new < o_start + length and o_start < new + length:
            who = "the student" if same_student else "the coach"
            raise ToolError("invalid_request", f"That time overlaps another upcoming session for {who} ({store.session_id(o)}). Pick another time.")

    store.set_session_start(s, new)
    result = {"session_id": sid, "old_datetime": iso(old) if old else None, "new_datetime": iso(new)}
    store.append_log("reschedule_session", caller, {"session_id": sid, "new_datetime": iso(new)}, result)
    return {"session": redact({k: v for k, v in s.items() if k != "_key"}, caller), "changed": True}


def _find_duplicate(items, **fields):
    return next((i for i in items if all(i[k] == v for k, v in fields.items())), None)


def escalate_to_coach(store, caller, a):
    sid = require_student(store, caller, a.get("student_id"))
    reason = _clean(a.get("reason"), "reason", 200)
    summary = _clean(a.get("summary"), "summary", 2000)
    coach = norm_id(pick(store.students[sid], ("coach_id", "coach", "assigned_coach")))
    if not coach or coach not in store.coaches:
        raise ToolError("not_found", f"{sid} has no assigned coach, so there is nobody to escalate to.")
    dup = _find_duplicate(store.tasks, student_id=sid, reason=reason, summary=summary, raised_by=caller["id"])
    if dup:
        return {**dup, "duplicate": True}
    task = {"task_id": f"T{len(store.tasks) + 1:04d}", "student_id": sid, "coach_id": coach, "reason": reason,
            "summary": summary, "raised_by": caller["id"], "raised_by_role": caller["role"],
            "status": "open", "created_at": iso(store.now)}
    store.tasks.append(task)
    store.append_log("escalate_to_coach", caller, {"student_id": sid, "reason": reason, "summary": summary}, {"task_id": task["task_id"]})
    return {**task, "duplicate": False}


def log_feedback(store, caller, a):
    sid = require_student(store, caller, a.get("student_id"))
    text = _clean(a.get("text"), "text", 2000)
    dup = _find_duplicate(store.feedback, student_id=sid, text=text, from_id=caller["id"])
    if dup:
        return {**dup, "duplicate": True}
    fb = {"feedback_id": f"F{len(store.feedback) + 1:04d}", "student_id": sid, "text": text,
          "from_id": caller["id"], "from_role": caller["role"], "created_at": iso(store.now)}
    store.feedback.append(fb)
    store.append_log("log_feedback", caller, {"student_id": sid, "text": text}, {"feedback_id": fb["feedback_id"]})
    return {**fb, "duplicate": False}


# ------------------------------------------------------------------- registry
TOOLS = {
    "list_students": (list_students,
        "List the students the current user may act for (a teen sees only themself, a parent their children, a coach "
        "their assigned students). Call this FIRST whenever you need a student_id, or when the user names a child. "
        "Optional 'name' filters by case-insensitive substring. An empty list means no match; it is not an error.",
        {"name": {"type": "string", "description": "Part of a student's name."}}, []),
    "get_roadmap": (get_roadmap,
        "Get a student's goals and milestones with their status. Use for 'what is left on the roadmap?'. "
        "not_found means no roadmap exists on file: say so, do not guess. forbidden means the user may not see this student.",
        {"student_id": SID_PROP}, ["student_id"]),
    "list_sessions": (list_sessions,
        "List a student's mentoring sessions. status='upcoming' gives future sessions that are not cancelled, soonest first; "
        "status='past' gives earlier sessions, latest first; omit status for all. Use for 'when is the next session?'. "
        "Always take session_id for reschedule_session from here.",
        {"student_id": SID_PROP, "status": {"type": "string", "enum": ["upcoming", "past"]}}, ["student_id"]),
    "get_progress": (get_progress,
        "Get dated progress entries for a student, oldest first. 'from' and 'to' are optional inclusive dates (YYYY-MM-DD). "
        "An empty list means nothing was logged in that window; say that instead of estimating progress.",
        {"student_id": SID_PROP, "from": {"type": "string", "description": "Start date, inclusive, YYYY-MM-DD."},
         "to": {"type": "string", "description": "End date, inclusive, YYYY-MM-DD."}}, ["student_id"]),
    "search_faqs": (search_faqs,
        "Search the program FAQs (fees, policies, how things work). Not for a student's own data. Pass the user's question in "
        "plain words. An empty 'matches' list means the FAQs do not cover it: do not answer from memory, offer escalate_to_coach. "
        "Entries marked possibly_outdated should be quoted with their last_updated date.",
        {"query": {"type": "string", "description": "The question in plain words."}}, ["query"]),
    "reschedule_session": (reschedule_session,
        "ACTION. Move one upcoming session to a new time. Only call after the user has clearly asked for a specific new date and time; "
        "if they have not, ask. new_datetime is ISO 8601 (a time without an offset is read as IST). Refused with invalid_request if "
        "the session is past/cancelled, the time is in the past, outside 07:00-21:00 IST, or double-books the student or coach. "
        "changed=false means it was already at that time.",
        {"session_id": {"type": "string", "description": "From list_sessions."},
         "new_datetime": {"type": "string", "description": "ISO 8601, e.g. 2026-12-22T16:00:00+05:30."}}, ["session_id", "new_datetime"]),
    "escalate_to_coach": (escalate_to_coach,
        "ACTION. Create a task for the student's own coach when you cannot resolve something (policy exception, concern, missing "
        "information). Use sparingly; it is a real task for a person. 'reason' is a short label; 'summary' is what the coach needs "
        "to know, written so they need not read the chat. Repeating an identical call returns the same task (duplicate=true).",
        {"student_id": SID_PROP, "reason": {"type": "string", "description": "Short label, max 200 chars."},
         "summary": {"type": "string", "description": "Details for the coach, max 2000 chars."}}, ["student_id", "reason", "summary"]),
    "log_feedback": (log_feedback,
        "ACTION. Record feedback or a complaint about the program or a session, in the user's own words. Call only when the user "
        "wants it recorded. It does not notify anyone; use escalate_to_coach if someone must act.",
        {"student_id": SID_PROP, "text": {"type": "string", "description": "The feedback, max 2000 chars."}}, ["student_id", "text"]),
}


def describe():
    return [{"name": n, "description": d, "input_schema": {"type": "object", "properties": p, "required": r,
                                                         "additionalProperties": False}}
            for n, (_, d, p, r) in TOOLS.items()]


def call(store, name, caller_id, role, args):
    if name not in TOOLS:
        raise ToolError("not_found", f"No tool named {name}.")
    if not isinstance(args, dict):
        raise ToolError("invalid_request", "args must be an object.")
    caller = access.identify(store, caller_id, role)
    fn, _, props, required = TOOLS[name]
    extra = set(args) - set(props)
    if extra:
        raise ToolError("invalid_request", f"Unknown argument(s): {', '.join(sorted(extra))}.")
    for k, spec in props.items():
        if k in args and args[k] is not None:
            if not isinstance(args[k], str):
                raise ToolError("invalid_request", f"{k} must be a string.")
            if "enum" in spec and args[k] not in spec["enum"]:
                raise ToolError("invalid_request", f"{k} must be one of {spec['enum']}.")
    for k in required:
        if args.get(k) in (None, "") and k != "student_id":
            raise ToolError("invalid_request", f"{k} is required.")
    return fn(store, caller, args)
