"""Replays data/sample_calls.json against the service and compares the SHAPE of data
(same keys), so a mismatch between our output and the official examples is caught.
Skipped when the file is absent or in a layout this test does not recognise."""
import json
import os
import tempfile
import unittest

from app.server import handle_tool
from app.store import Store

DATA = os.environ.get("DATA_DIR", "data")
PATH = os.path.join(DATA, "sample_calls.json")


def _calls(raw):
    items = raw if isinstance(raw, list) else [dict(v, tool=k) if isinstance(v, dict) else v for k, v in raw.items()] \
        if isinstance(raw, dict) else []
    for it in items:
        if not isinstance(it, dict):
            continue
        req = it.get("request") or it.get("call") or it.get("input") or it
        resp = it.get("response") or it.get("expected") or it.get("output")
        tool = it.get("tool") or it.get("name") or req.get("tool")
        if tool and isinstance(req, dict) and "caller_id" in req and isinstance(resp, dict):
            yield tool, req, resp


@unittest.skipUnless(os.path.exists(PATH) and os.path.exists(os.path.join(DATA, "meta.json")), "no sample_calls.json")
class SampleCalls(unittest.TestCase):
    def test_shapes_match(self):
        calls = list(_calls(json.load(open(PATH, encoding="utf-8"))))
        if not calls:
            self.skipTest("sample_calls.json layout not recognised")
        for tool, req, expected in calls:
            with self.subTest(tool=tool):
                log = tempfile.NamedTemporaryFile(delete=False).name
                got = handle_tool(Store(DATA, log), tool, req)
                os.unlink(log)
                self.assertEqual(got["ok"], expected["ok"], got)
                if expected["ok"] and isinstance(expected.get("data"), dict):
                    self.assertEqual(set(got["data"]), set(expected["data"]),
                                     "top-level keys of data differ from sample_calls.json: adjust the tool's output")
