"""Every privacy rule lives in this file. Tools never decide who may see what."""
from .errors import ToolError
from .store import id_list, norm_id, pick

ROLES = ("teen", "parent", "coach")
HIDDEN_FROM_FAMILY = ("internal", "private", "coach_only", "confidential", "staff_only")


def identify(store, caller_id, role):
    """The caller must exist in the table for their claimed role."""
    if role not in ROLES:
        raise ToolError("invalid_request", f"role must be one of {', '.join(ROLES)}.")
    if not isinstance(caller_id, str) or not caller_id.strip():
        raise ToolError("invalid_request", "caller_id must be a non-empty string.")
    cid = norm_id(caller_id)
    table = {"teen": store.students, "parent": store.parents, "coach": store.coaches}[role]
    if cid not in table:
        raise ToolError("forbidden", "Caller is not a known user for that role.")
    return {"id": cid, "role": role}


def _linked(a_id, b_id, a_list, b_list):
    """Two records each may list the other. A link needs at least one side to
    affirm it and neither side that has data to contradict it."""
    affirm = (a_list is not None and b_id in a_list) or (b_list is not None and a_id in b_list)
    contradict = (a_list is not None and b_id not in a_list) or (b_list is not None and a_id not in b_list)
    return affirm and not contradict


def can_access_student(store, caller, sid):
    stu = store.students.get(sid)
    if stu is None:
        return False
    if caller["role"] == "teen":
        return caller["id"] == sid
    if caller["role"] == "parent":
        p = store.parents[caller["id"]]
        return _linked(caller["id"], sid,
                       id_list(pick(p, ("student_ids", "children", "students", "student_id"))),
                       id_list(pick(stu, ("parent_ids", "parents", "parent_id", "guardian_ids"))))
    c = store.coaches[caller["id"]]
    return _linked(caller["id"], sid,
                   id_list(pick(c, ("student_ids", "students"))),
                   id_list(pick(stu, ("coach_id", "coach", "assigned_coach", "coach_ids"))))


def accessible_students(store, caller):
    return [sid for sid in store.students if can_access_student(store, caller, sid)]


def require_student(store, caller, sid):
    """Unknown id -> not_found. Known but not yours -> forbidden."""
    if not isinstance(sid, str) or not sid.strip():
        raise ToolError("invalid_request", "student_id must be a non-empty string.")
    sid = norm_id(sid)
    if sid not in store.students:
        raise ToolError("not_found", f"No student with id {sid}.")
    if not can_access_student(store, caller, sid):
        raise ToolError("forbidden", "You are not allowed to access this student.")
    return sid


def resolve_student(store, caller, sid):
    """student_id may be omitted only when there is exactly one possible answer."""
    if sid not in (None, ""):
        return require_student(store, caller, sid)
    mine = accessible_students(store, caller)
    if len(mine) == 1:
        return mine[0]
    if not mine:
        raise ToolError("not_found", "No students are linked to this caller.")
    names = ", ".join(f"{s} ({store.students[s].get('name', '?')})" for s in mine)
    raise ToolError("needs_clarification", f"Which student? This caller can act for: {names}. Pass student_id.")


def require_session(store, caller, session_id):
    sid = norm_id(session_id)
    s = store.sessions.get(sid)
    if s is None:
        raise ToolError("not_found", f"No session with id {sid}.")
    require_student(store, caller, store.session_student(s) or "")
    return sid, s


def redact(value, caller):
    """Coach-only fields are removed for teens and parents, at any depth."""
    if caller["role"] == "coach":
        return value
    if isinstance(value, dict):
        return {k: redact(v, caller) for k, v in value.items()
                if not any(h in k.lower() for h in HIDDEN_FROM_FAMILY)}
    if isinstance(value, list):
        return [redact(v, caller) for v in value]
    return value
