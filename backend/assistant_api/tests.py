from __future__ import annotations

from pathlib import Path
import tempfile
from unittest.mock import patch

import cv2
import numpy as np
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from assistant_api.security import SecurityGuardianService
from assistant_api.speech_guard import VoiceIdentityService, parse_directed_utterance
from assistant_api.tools.code_repo_reader import CodeRepoReaderTool
from assistant_api.tools.document_reader import DocumentReaderTool
from assistant_api.tools.registry import ToolRegistry
from assistant_api.tools.system_health import SystemHealthTool
from vortex.core.face_engine import (
    DetectedFace,
    FaceRecognitionEngine,
    analyze_frame_quality,
    enhance_webcam_frame,
    l2_normalize,
)


class FaceEngineTests(TestCase):
    def test_frame_quality_and_enhancement_handles_dark_and_obstructed_frames(self) -> None:
        black = np.zeros((480, 640, 3), dtype=np.uint8)
        m_black = analyze_frame_quality(black)
        self.assertTrue(m_black.is_obstructed)

        # Dim lit room (not covered, but low light)
        dim = np.full((480, 640, 3), 42, dtype=np.uint8)
        cv2.rectangle(dim, (200, 120), (440, 360), (72, 68, 65), -1)
        m_dim = analyze_frame_quality(dim)
        self.assertFalse(m_dim.is_obstructed)
        self.assertTrue(m_dim.is_low_light)

        enhanced, mode = enhance_webcam_frame(dim, strength="auto")
        self.assertEqual(mode, "low_light")
        self.assertEqual(enhanced.shape, dim.shape)
        self.assertGreater(float(np.mean(enhanced)), float(np.mean(dim)))

    def test_gallery_loads_legacy_faceprint_and_scores_owner_vs_stranger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            owner_vec = l2_normalize(np.linspace(1.0, 2.0, 512, dtype=np.float32))
            stranger_vec = l2_normalize(-owner_vec)
            np.save(data_dir / "faceprint.npy", owner_vec)

            engine = FaceRecognitionEngine(
                data_dir=data_dir,
                unlock_threshold=0.45,
                keepalive_threshold=0.37,
            )
            gallery = engine.load_gallery()
            self.assertEqual(gallery.count, 1)

            frame = np.full((480, 640, 3), 120, dtype=np.uint8)
            owner_face = DetectedFace(
                bbox=np.array([180, 100, 420, 340], dtype=np.float32),
                det_score=0.92,
                landmarks=np.zeros((5, 2), dtype=np.float32),
                area=240 * 240,
                sharpness=55.0,
                brightness=120.0,
                frontal_score=0.9,
                embedding=owner_vec,
            )
            with patch.object(engine, "detect_and_embed", return_value=(owner_face, "none")):
                res_owner = engine.match_frame(frame)
            self.assertTrue(res_owner.matched)
            self.assertGreater(res_owner.score, 0.99)

            stranger_face = DetectedFace(
                bbox=owner_face.bbox,
                det_score=0.92,
                landmarks=owner_face.landmarks,
                area=owner_face.area,
                sharpness=55.0,
                brightness=120.0,
                frontal_score=0.9,
                embedding=stranger_vec,
            )
            with patch.object(engine, "detect_and_embed", return_value=(stranger_face, "none")):
                res_stranger = engine.match_frame(frame)
            self.assertFalse(res_stranger.matched)
            self.assertLess(res_stranger.score, 0.0)

            # Adding multi-template embeddings persists face_gallery.npz and updates centroid
            updated = engine.add_gallery_embeddings([owner_vec, owner_vec], ["front", "left"], replace=True)
            self.assertEqual(updated.count, 2)
            self.assertTrue((data_dir / "face_gallery.npz").is_file())


@override_settings(VORTEX_SECURITY_ENABLED=True)
class SecurityGuardianAndAPITests(TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp_dir.name)
        owner_vec = l2_normalize(np.ones(512, dtype=np.float32))
        np.save(self.data_dir / "faceprint.npy", owner_vec)

        self.guardian = SecurityGuardianService(data_dir=self.data_dir)
        # Prevent hardware webcam thread from opening during unit tests
        self.guardian.start = lambda: None  # type: ignore[method-assign]
        self.client = APIClient()

    def tearDown(self) -> None:
        self.guardian.stop()
        self.tmp_dir.cleanup()

    def test_pin_lifecycle_lock_guard_and_api_gating(self) -> None:
        with patch("assistant_api.views.get_security_guardian", return_value=self.guardian):
            health = self.client.get("/api/health/")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(health.json()["status"], "ok")
            self.assertEqual(health.json()["api_version"], 3)

            status_res = self.client.get("/api/security/status/")
            self.assertEqual(status_res.status_code, 200)
            self.assertTrue(status_res.json()["locked"])
            self.assertTrue(status_res.json()["can_setup_bypass"])
            self.assertIn("Scanning your face", status_res.json()["event"]["speech"])

            # Chat must be blocked while locked
            blocked_chat = self.client.post("/api/chat/", {"message": "hello"}, format="json")
            self.assertEqual(blocked_chat.status_code, 423)

            # Set backup PIN (allowed on initial setup before PIN exists)
            pin_res = self.client.post("/api/security/pin/set/", {"new_pin": "2580"}, format="json")
            self.assertEqual(pin_res.status_code, 200)
            self.assertTrue(pin_res.json()["security"]["has_pin"])
            self.assertFalse(pin_res.json()["security"]["can_setup_bypass"])

            # Setup bypass must now be forbidden permanently
            bypass_res = self.client.post("/api/security/setup-bypass/", {}, format="json")
            self.assertEqual(bypass_res.status_code, 403)

            # Wrong PIN fails with 403
            bad_pin = self.client.post("/api/security/unlock-pin/", {"pin": "0000"}, format="json")
            self.assertEqual(bad_pin.status_code, 403)

            # Correct PIN unlocks
            good_pin = self.client.post("/api/security/unlock-pin/", {"pin": "2580"}, format="json")
            self.assertEqual(good_pin.status_code, 200)
            self.assertFalse(good_pin.json()["security"]["locked"])

            # Chat works once unlocked (mocking AssistantService to avoid loading LLM/SentenceTransformer)
            with patch("assistant_api.views.get_assistant_service") as mock_svc:
                mock_svc.return_value.build_embedding.return_value = []
                mock_svc.return_value.build_reply.return_value.content = "Systems active."
                mock_svc.return_value.build_reply.return_value.source = "test"
                mock_svc.return_value.build_reply.return_value.retrieved_memories = []
                mock_svc.return_value.build_reply.return_value.tool_results = []

                chat_res = self.client.post("/api/chat/", {"message": "hello"}, format="json")
                self.assertEqual(chat_res.status_code, 201)
                self.assertEqual(chat_res.json()["assistant_message"]["content"], "Systems active.")

            # Settings update persists
            cfg_res = self.client.post(
                "/api/security/settings/",
                {"absence_lock_seconds": 12.0, "unlock_threshold": 0.43},
                format="json",
            )
            self.assertEqual(cfg_res.status_code, 200)
            self.assertEqual(cfg_res.json()["security"]["config"]["absence_lock_seconds"], 12.0)

            # Manual lock re-blocks chat
            lock_res = self.client.post("/api/security/lock/", {"reason": "manual_lock"}, format="json")
            self.assertEqual(lock_res.status_code, 200)
            self.assertTrue(lock_res.json()["locked"])
            blocked_again = self.client.post("/api/chat/", {"message": "hello"}, format="json")
            self.assertEqual(blocked_again.status_code, 423)

            # Unlock via PIN and verify telemetry, document/repo readers, and notes CRUD
            self.client.post("/api/security/unlock-pin/", {"pin": "2580"}, format="json")
            telemetry_res = self.client.get("/api/system/telemetry/")
            self.assertEqual(telemetry_res.status_code, 200)
            self.assertIn("ram_percent", telemetry_res.json())

            note_create = self.client.post("/api/memory/notes/", {"text": "Test note from API"}, format="json")
            self.assertEqual(note_create.status_code, 201)
            note_id = note_create.json()["id"]
            note_list = self.client.get("/api/memory/notes/")
            self.assertEqual(note_list.status_code, 200)
            self.assertTrue(any(n["id"] == note_id for n in note_list.json()["notes"]))
            note_del = self.client.delete(f"/api/memory/notes/?id={note_id}")
            self.assertEqual(note_del.status_code, 200)
            self.assertTrue(note_del.json()["ok"])


class AssistantToolsTests(TestCase):
    def test_document_code_and_system_health_tools(self) -> None:
        doc_res = DocumentReaderTool().run("please read README.md")
        self.assertTrue(doc_res.success)
        self.assertEqual(doc_res.data[0]["title"], "README.md")

        repo_res = CodeRepoReaderTool().run("inspect project context")
        self.assertTrue(repo_res.success)
        self.assertGreaterEqual(len(repo_res.data), 1)

        health_res = SystemHealthTool().run("check battery and ram")
        self.assertTrue(health_res.success)
        self.assertIn("ram_percent", health_res.data[0])

        registry = ToolRegistry()
        self.assertNotIn("meeting_agent", registry.choose_tools("do I have a meeting today?"))
        self.assertEqual(registry.choose_tools("join https://meet.google.com/abc-defg-hij"), ["meeting_agent"])
        self.assertEqual(registry.choose_tools("increase volume"), ["system_control"])


class SpeechGuardTests(TestCase):
    def test_wake_phrase_and_casual_conversation_filtering(self) -> None:
        # Normal talking to a friend or on phone -> ignored
        r1 = parse_directed_utterance("hey man what are you doing tonight")
        self.assertFalse(r1.accepted)
        self.assertEqual(r1.reason, "no_wake_word")

        # Casual mention of Vortex inside a narrative -> ignored
        r2 = parse_directed_utterance("I was telling my friend about vortex project yesterday")
        self.assertFalse(r2.accepted)
        self.assertEqual(r2.reason, "casual_mention")

        # Direct prefix command -> accepted with stripped command
        r3 = parse_directed_utterance("Hey Vortex, open Chrome")
        self.assertTrue(r3.accepted)
        self.assertEqual(r3.action, "command")
        self.assertEqual(r3.command, "open Chrome")

        # Suffix wake -> accepted
        r4 = parse_directed_utterance("check battery and RAM, Vortex")
        self.assertTrue(r4.accepted)
        self.assertEqual(r4.action, "command")
        self.assertEqual(r4.command, "check battery and RAM")

        # Solo wake -> activates follow-up window
        r5 = parse_directed_utterance("Hey Vortex")
        self.assertTrue(r5.accepted)
        self.assertEqual(r5.action, "wake_only")

        # Follow-up window accepts direct command, rejects filler, supports sleep
        r6 = parse_directed_utterance("open calculator", in_followup_window=True)
        self.assertTrue(r6.accepted)
        self.assertEqual(r6.command, "open calculator")

        r7 = parse_directed_utterance("hmm", in_followup_window=True)
        self.assertFalse(r7.accepted)

        r8 = parse_directed_utterance("stop listening", in_followup_window=True)
        self.assertTrue(r8.accepted)
        self.assertEqual(r8.action, "sleep")

    def test_voice_identity_gallery_loads_and_scores(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            owner = np.ones(256, dtype=np.float32)
            owner /= np.linalg.norm(owner)
            np.save(data_dir / "voiceprint.npy", owner)

            svc = VoiceIdentityService(data_dir=data_dir)
            status = svc.get_status()
            self.assertTrue(status["has_voiceprint"])
            self.assertEqual(status["profile_source"], "legacy_voiceprint")

            with patch.object(svc, "embed_audio", return_value=owner):
                ok, score = svc.verify_speaker(np.ones(16000, dtype=np.float32), 1.0)
                self.assertTrue(ok)
                self.assertGreater(score, 0.99)

            stranger = -owner
            with patch.object(svc, "embed_audio", return_value=stranger):
                ok2, score2 = svc.verify_speaker(np.ones(16000, dtype=np.float32), 1.0)
                self.assertFalse(ok2)
                self.assertLess(score2, 0.0)


