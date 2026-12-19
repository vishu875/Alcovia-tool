# Alcovia tool layer

HTTP service with the eight assistant tools. Python 3.10+, **no dependencies**.

```bash
python3 -m app                      # serves on :8000, reads ./data, writes ./actions_log.jsonl
PORT=9000 DATA_DIR=data python3 -m app
python3 -m unittest discover -s tests -t .      # tests
```

`GET /tools`, `POST /tools/<name>`, `POST /reset` as in the brief. Tool errors come back as HTTP 200 with `ok:false`.

## Layout
- `app/access.py` – **all** privacy rules (who is linked to whom, redaction). Tools never decide access themselves.
- `app/tools.py` – the 8 tools, their descriptions/schemas, and the action rules.
- `app/store.py` – loading, normalising, state, action log. `app/dates.py` – date parsing that returns `None` instead of guessing.
- `tests/` – fixtures in `tests/fixtures` are deliberately messy; `test_sample_calls.py` checks our output shape against `data/sample_calls.json`.

## What I looked for in the data  (EDIT after running against the real `data/`)
Defences are built in for: duplicate ids, one-sided or contradicting parent/coach links, mixed date formats (`dd/mm/yyyy`
read day-first), unreadable dates, stale `status` fields, cancelled sessions, outdated FAQs, coach-only fields.
Startup prints every data issue it finds. *Fill in here what the real files actually contained.*

## Decisions and assumptions
- **Identity**: the caller must exist in the table for their `role`; otherwise `forbidden`. A teen id sent as `parent` fails.
- **Links**: a parent/coach is linked to a student only if at least one record lists the other and *neither* record with data contradicts it. Disagreement means deny.
- **Errors**: unknown student/session -> `not_found`; exists but not yours -> `forbidden` (this reveals that an id exists; I judged that acceptable for ids and the clearer error more useful). Unreadable input -> `invalid_request`. `student_id` omitted: teen defaults to self, anyone with exactly one student gets that student, otherwise `needs_clarification` listing only their own students.
- **Redaction**: fields whose names contain `internal`, `private`, `coach_only`, `confidential`, `staff_only` are removed for teens and parents. `list_students` returns an allow-list (id, name, grade, coach_id) so contact details cannot leak.
- **Sessions**: upcoming/past is computed from the date versus `meta.json` "now", not from the `status` text. Cancelled sessions are never "upcoming". Unreadable dates are left out of filtered lists with a `warning`, never placed in a bucket.
- **No guessing**: missing roadmap -> `not_found`; FAQ search needs >=50% of the query's meaningful words to match, else an empty list; FAQs older than 365 days are flagged `possibly_outdated`.
- **Reschedule**: only upcoming sessions; new time must be in the future, 07:00–21:00 IST, and must not overlap another upcoming session of the same student or coach (default length 60 min). Naive times are read as IST. Same time again = `changed:false`, not logged. Whether a 24-hour notice rule applies depends on the FAQs: not enforced, constant is easy to add.
- **Escalate / feedback**: need access to the student; escalate needs an assigned coach; identical repeats return the original record (`duplicate:true`) and are not logged twice; text is stored verbatim and never interpreted.
- **State**: in memory; startup and `/reset` restore the data and empty `actions_log.jsonl`. Only successful actions are logged.
