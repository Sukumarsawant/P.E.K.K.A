"""Offline unit and FastAPI integration tests for P.E.K.K.A."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from engine.main import app
from engine.vision.docs import read_document
from engine.voice.intent import detect_intent, offline_fallback_intent
from engine.voice.memory import SessionMemory
from engine.voice.permissions import PermissionLayer
from engine.voice.pipeline import PekkaPipeline


class _DummySTT:
    ready = True
    status = "ready"
    model_name = "parakeet-test"
    error = None

    class parakeet:
        ready = True

    class whisper:
        ready = False


class OfflineIntentAndPermissionsTests(unittest.TestCase):
    def test_offline_fast_rules_and_safety_blocks(self) -> None:
        status_intent = offline_fallback_intent("Hey P.E.K.K.A check system status")
        self.assertEqual(status_intent.intent, "tool")
        self.assertEqual(status_intent.tool, {"name": "pekka_act", "args": {"action": "system_status"}})

        folder_intent = offline_fallback_intent("open my downloads folder")
        self.assertEqual(folder_intent.tool, {"name": "pekka_act", "args": {"action": "open_folder", "name": "downloads"}})

        blocked_intent = offline_fallback_intent("pay 500 rupees right now")
        self.assertEqual(blocked_intent.intent, "blocked")

    def test_permission_layer_blocks_secret_fields_and_requires_approval_on_send(self) -> None:
        perms = PermissionLayer(full_control=True, saved={})
        secret = offline_fallback_intent("type 1234")
        secret_act = secret.__class__(
            intent="tool",
            tool={"name": "pekka_act", "args": {"action": "type_into", "label": "Password", "text": "1234"}},
        )
        d_secret = perms.check(secret_act)
        self.assertTrue(d_secret.blocked)
        self.assertFalse(d_secret.allowed)

        risky_click = secret.__class__(
            intent="tool",
            tool={"name": "pekka_act", "args": {"action": "click_text", "text": "Send"}},
        )
        d_send = perms.check(risky_click)
        self.assertTrue(d_send.needs_approval)
        self.assertFalse(d_send.allowed)

        d_send_approved = perms.check(risky_click, approval=True)
        self.assertTrue(d_send_approved.allowed)

    def test_local_document_reader(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "lab_report.txt"
            sample.write_text("Experiment 1: Pendulum\n\nFinal Table: T=2.01s g=9.81 m/s^2\n", encoding="utf-8")
            res = read_document(str(sample), query="final table")
            self.assertTrue(res["success"])
            self.assertTrue(any("9.81" in p["text"] for p in res["passages"]))


class OfflinePipelineAndApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_turn_approval_and_memory_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mem = SessionMemory(db_path=Path(tmp) / "test_mem.db")
            pipeline = PekkaPipeline(stt=_DummySTT(), llm=None, memory=mem)

            res1 = await pipeline.run(transcript="click Send button")
            self.assertTrue(res1.permission.needs_approval)
            self.assertIn("Yes, go ahead", res1.response_text)

            res2 = await pipeline.run(transcript="cancel")
            self.assertEqual(res2.response_text, "Cancelled.")
            self.assertIsNone(pipeline.pending_summary())

            res3 = await pipeline.run(transcript="check system status")
            self.assertTrue((res3.tool_result or {}).get("ok"))

    async def test_detect_intent_without_llm(self) -> None:
        intent = await detect_intent(None, "Hey PEKKA what's on my screen?")
        self.assertEqual(intent.tool_name, "pekka_ocr")


class FastApiOfflineRoutesTests(unittest.TestCase):
    def test_status_is_offline_and_online_endpoints_removed(self) -> None:
        prev_listen = os.environ.get("PEKKA_CONTINUOUS_LISTEN")
        os.environ["PEKKA_CONTINUOUS_LISTEN"] = "false"
        try:
            with TestClient(app) as client:
                status = client.get("/api/voice/status")
                self.assertEqual(status.status_code, 200)
                body = status.json()
                self.assertTrue(body.get("offline"))
                self.assertNotIn("gemini", body)
                self.assertNotIn("live", body)

                # Ensure cloud live/mode endpoints no longer exist.
                self.assertEqual(client.post("/api/voice/live/start").status_code, 404)
                self.assertEqual(client.post("/api/voice/mode", json={"mode": "auto"}).status_code, 404)

                cmd = client.post("/api/voice/command", json={"transcript": "check system status"})
                self.assertEqual(cmd.status_code, 200)
                self.assertTrue((cmd.json().get("tool_result") or {}).get("ok"))
        finally:
            if prev_listen is None:
                os.environ.pop("PEKKA_CONTINUOUS_LISTEN", None)
            else:
                os.environ["PEKKA_CONTINUOUS_LISTEN"] = prev_listen


if __name__ == "__main__":
    unittest.main()
