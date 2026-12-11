from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import time
from unittest.mock import patch
import zipfile
import zlib

import cv2
import numpy as np
from django.test import TestCase, override_settings
from PIL import Image, ImageDraw, ImageFont
from rest_framework.test import APIClient

from assistant_api.proactive import ProactiveEngine, parse_reminder_request
from assistant_api.security import SecurityGuardianService
from assistant_api.services import AssistantService
from assistant_api.speech import SpeechTranscriptionService
from assistant_api.speech_guard import (
    AlwaysOnSpeechService,
    VoiceIdentityService,
    analyze_speech_energy,
    decode_audio_to_16k_mono,
    parse_directed_utterance,
)
from assistant_api.tools.code_repo_reader import CodeRepoReaderTool
from assistant_api.tools.desktop_input_control import DesktopInputControlTool
from assistant_api.tools.document_reader import DocumentReaderTool
from assistant_api.tools.registry import ToolRegistry
from assistant_api.tools.screen_observer import ScreenObserverTool, run_windows_ocr
from assistant_api.tools.system_health import SystemHealthTool
from assistant_api.tools.wikipedia import WikipediaTool
from assistant_api.tools.workflow_tool import WorkflowTool
from vortex.core.task_planner import TaskPlanner
from vortex.core.face_engine import (
    DetectedFace,
    FaceMatchResult,
    FaceRecognitionEngine,
    analyze_frame_quality,
    enhance_webcam_frame,
    l2_normalize,
)
from vortex.core.liveness import (
    FacialGeometry,
    LivenessChallengeTracker,
    PassiveSpoofDetector,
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
            self.assertEqual(health.json()["api_version"], 13)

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
                {"absence_lock_seconds": 12.0, "unlock_threshold": 0.43, "liveness_mode": "passive"},
                format="json",
            )
            self.assertEqual(cfg_res.status_code, 200)
            self.assertEqual(cfg_res.json()["security"]["config"]["absence_lock_seconds"], 12.0)
            self.assertEqual(cfg_res.json()["security"]["config"]["liveness_mode"], "passive")
            cfg_back = self.client.post("/api/security/settings/", {"liveness_mode": "challenge"}, format="json")
            self.assertEqual(cfg_back.json()["security"]["config"]["liveness_mode"], "challenge")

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
        self.assertEqual(registry.choose_tools("open settings"), ["desktop_app_control"])
        self.assertEqual(registry.choose_tools("click at 450, 320"), ["desktop_input_control"])
        self.assertEqual(registry.choose_tools("double click Save"), ["desktop_input_control"])
        self.assertEqual(registry.choose_tools("scroll down 4"), ["desktop_input_control"])
        self.assertEqual(registry.choose_tools("press ctrl+s"), ["desktop_input_control"])
        self.assertEqual(registry.choose_tools("list open windows"), ["window_manager"])
        self.assertEqual(registry.choose_tools("minimize notepad"), ["window_manager"])
        self.assertEqual(registry.choose_tools("search lofi beats on youtube"), ["browser_automation"])
        self.assertEqual(
            registry._split_compound_actions("open notepad and type hello world"),
            ["open notepad", "type hello world"],
        )
        self.assertEqual(
            registry._split_compound_actions("type hello and goodbye in notepad"),
            [],
        )

    def test_desktop_input_window_and_fast_action_routing(self) -> None:
        from assistant_api.policy import Phase1Policy
        from assistant_api.services import AssistantService
        from assistant_api.tools.desktop_input_control import DesktopInputControlTool
        from assistant_api.tools.window_manager import WindowManagerTool

        policy = Phase1Policy()
        self.assertTrue(policy.evaluate(query="delete last word", tool_name="desktop_input_control").allowed)
        self.assertFalse(policy.evaluate(query="delete last word", tool_name="desktop_input_control").requires_confirmation)
        self.assertFalse(policy.evaluate(query="send password to user", tool_name="desktop_input_control").allowed)
        self.assertTrue(policy.evaluate(query="send email to bob", tool_name="desktop_input_control").requires_confirmation)

        inp = DesktopInputControlTool()
        with patch("assistant_api.tools.desktop_input_control.ctypes.windll.user32.SetCursorPos") as mk_pos, patch(
            "assistant_api.tools.desktop_input_control._send_inputs"
        ) as mk_send:
            res_click = inp.run("click at 500, 300")
            self.assertTrue(res_click.success)
            mk_pos.assert_called_with(500, 300)
            self.assertGreaterEqual(mk_send.call_count, 1)

            res_scroll = inp.run("scroll down 3")
            self.assertTrue(res_scroll.success)

            res_hotkey = inp.run("press ctrl+t")
            self.assertTrue(res_hotkey.success)

            res_type = inp.run("type hello")
            self.assertTrue(res_type.success)

        wm = WindowManagerTool()
        with patch("assistant_api.tools.window_manager._list_visible_windows", return_value=[(101, "Notepad - Notes")]):
            res_list = wm.run("list open windows")
            self.assertTrue(res_list.success)
            self.assertIn("Notepad - Notes", res_list.data[0]["windows"])

        svc = AssistantService()
        svc.embedding_service.embed_text = lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("Should skip embedding on direct action"))  # type: ignore[method-assign]
        with patch.object(svc.tool_registry.desktop_app_control, "run") as mk_app:
            from assistant_api.tools.base import ToolResult

            mk_app.return_value = ToolResult(
                name="desktop_app_control",
                success=True,
                summary="Opened settings.",
                data=[{"action": "open", "app": "settings", "status": "opened"}],
            )
            rep = svc.build_reply(
                user_text="open settings",
                history=[],
                user_id="local-user",
                conversation_id=None,
            )
            self.assertEqual(rep.source, "tool_direct")
            self.assertIn("settings", rep.content.lower())

        # Compound "check battery and RAM" must not duplicate the telemetry sentence
        with patch.object(svc.tool_registry.system_health, "run") as mk_health:
            from assistant_api.tools.base import ToolResult

            mk_health.return_value = ToolResult(
                name="system_health",
                success=True,
                summary="Battery 99%, RAM 50%.",
                data=[{"battery_percent": 99, "ac_plugged_in": True, "ram_percent": 50, "ram_used_gb": 8, "ram_total_gb": 16}],
            )
            rep_health = svc.build_reply(
                user_text="check battery and RAM",
                history=[],
                user_id="local-user",
                conversation_id=None,
            )
            self.assertEqual(rep_health.content.count("System telemetry"), 1)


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

        # Solo wake -> activates follow-up window (including Whisper duplicate wake echo)
        r5 = parse_directed_utterance("Hey Vortex")
        self.assertTrue(r5.accepted)
        self.assertEqual(r5.action, "wake_only")

        r5b = parse_directed_utterance("Hey Vortex, Hey Vortex,")
        self.assertTrue(r5b.accepted)
        self.assertEqual(r5b.action, "wake_only")

        r5c = parse_directed_utterance("Hey Vortex, Vortex, open Chrome")
        self.assertTrue(r5c.accepted)
        self.assertEqual(r5c.action, "command")
        self.assertEqual(r5c.command, "open Chrome")

        # Follow-up window accepts direct command, rejects filler, supports sleep
        r6 = parse_directed_utterance("open calculator", in_followup_window=True)
        self.assertTrue(r6.accepted)
        self.assertEqual(r6.command, "open calculator")

        r7 = parse_directed_utterance("hmm", in_followup_window=True)
        self.assertFalse(r7.accepted)

        r8 = parse_directed_utterance("stop listening", in_followup_window=True)
        self.assertTrue(r8.accepted)
        self.assertEqual(r8.action, "sleep")

        # Smart always-on direct commands work even WITHOUT "Hey Vortex" while blocking casual talk
        for cmd_text, expected in [
            ("open Chrome", "open Chrome"),
            ("check battery and RAM", "check battery and RAM"),
            ("increase volume", "increase volume"),
            ("can you lock the laptop", "lock the laptop"),
            ("what time is it", "what time is it"),
            ("scroll down", "scroll down"),
        ]:
            d = parse_directed_utterance(cmd_text, in_followup_window=False, allow_direct_commands=True)
            self.assertTrue(d.accepted, cmd_text)
            self.assertEqual(d.action, "command")
            self.assertEqual(d.reason, "direct_command")
            self.assertEqual(d.command, expected)

            # Strict mode still requires explicit wake word
            strict = parse_directed_utterance(cmd_text, in_followup_window=False, allow_direct_commands=False)
            self.assertFalse(strict.accepted, cmd_text)

        for casual_text in [
            "yeah I'll call you back after dinner",
            "mom where is my phone charger",
            "open the door please",
            "I am talking to my friend about Chrome",
            "how are you doing bro",
            "wait a second hold on",
        ]:
            c = parse_directed_utterance(casual_text, in_followup_window=False, allow_direct_commands=True)
            self.assertFalse(c.accepted, f"Should ignore casual speech: {casual_text}")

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

    def test_quiet_mic_enrollment_and_silence_rejection(self) -> None:
        import io
        import wave

        with tempfile.TemporaryDirectory() as tmp:
            svc = VoiceIdentityService(data_dir=Path(tmp))

            # Build 2.4s quiet laptop-mic clip with 0.5s lead/tail silence (active rms ~0.0021)
            t = np.linspace(0, 2.4, 38400, endpoint=False, dtype=np.float32)
            tone = (
                0.55 * np.sin(2 * np.pi * 160 * t)
                + 0.30 * np.sin(2 * np.pi * 320 * t)
                + 0.15 * np.sin(2 * np.pi * 480 * t)
            )
            env = np.ones_like(t)
            env[:8000] = 0.01
            env[-8000:] = 0.01
            quiet_speech = (tone * env * 0.003).astype(np.float32)

            metrics = analyze_speech_energy(quiet_speech)
            self.assertGreater(metrics["active_rms"], 0.0012)
            self.assertGreater(metrics["active_seconds"], 1.0)

            steady_quiet = (tone * 0.004).astype(np.float32)
            steady_metrics = analyze_speech_energy(steady_quiet)
            self.assertGreater(steady_metrics["active_seconds"], 1.8)

            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes((quiet_speech * 32767.0).astype(np.int16).tobytes())
            decoded, dur = decode_audio_to_16k_mono(buf.getvalue())
            self.assertAlmostEqual(dur, 2.4, places=2)

            ok, detail, status = svc.enroll_sample(decoded, reset=True)
            self.assertTrue(ok, detail)
            self.assertEqual(status["staging_count"], 1)

            # Pure ambient silence (~0.00002 rms) must be rejected cleanly
            silence = np.full(32000, 0.00002, dtype=np.float32)
            ok_sil, msg_sil, _ = svc.enroll_sample(silence, reset=False)
            self.assertFalse(ok_sil)
            self.assertIn("No clear voice detected", msg_sil)

    def test_whisper_cuda_runtime_falls_back_to_cpu_and_wiki_sanitizes(self) -> None:
        from django.core.files.uploadedfile import SimpleUploadedFile
        import io
        import wave

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            t = np.linspace(0, 1.2, 19200, endpoint=False, dtype=np.float32)
            wf.writeframes((np.sin(2 * np.pi * 220 * t) * 0.1 * 32767).astype(np.int16).tobytes())

        class FakeCudaFailModel:
            def transcribe(self, *args, **kwargs):
                raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")

        class FakeSeg:
            text = "Hey Vortex open Chrome"
            no_speech_prob = 0.05
            avg_logprob = -0.2

        class FakeInfo:
            language = "en"
            duration = 1.2

        class FakeCpuModel:
            def transcribe(self, *args, **kwargs):
                return [FakeSeg()], FakeInfo()

        stt = SpeechTranscriptionService()
        stt._model = FakeCudaFailModel()
        with patch("faster_whisper.WhisperModel", return_value=FakeCpuModel()) as mk:
            res = stt.transcribe(SimpleUploadedFile("test.wav", buf.getvalue(), content_type="audio/wav"))
            self.assertEqual(res.text, "Hey Vortex open Chrome")
            mk.assert_called_once()

        always_on = AlwaysOnSpeechService()
        always_on._model = FakeCudaFailModel()
        with patch("faster_whisper.WhisperModel", return_value=FakeCpuModel()), patch.object(
            always_on.voice_id, "verify_speaker", return_value=(True, 0.91)
        ):
            out = always_on.process_passive_audio(audio_bytes=buf.getvalue(), require_wake_word=True)
            self.assertTrue(out["accepted"])
            self.assertEqual(out["command"], "open Chrome")

        wiki = WikipediaTool()
        self.assertEqual(wiki._clean_search_query("reply in one short sentence: what is the capital of France?"), "capital of France")


class LivenessAndAntiSpoofTests(TestCase):
    def test_passive_spoof_blocks_held_bezel_card_but_allows_natural_sway(self) -> None:
        detector = PassiveSpoofDetector()
        rng = np.random.default_rng(11)
        bg = np.clip(60 + rng.normal(0, 7, (480, 640, 3)), 0, 255).astype(np.uint8)

        # Simulated real person sitting in front of textured static room background
        f1 = bg.copy()
        cv2.ellipse(f1, (320, 240), (72, 95), 0, 0, 360, (145, 175, 210), -1)
        cv2.circle(f1, (295, 220), 7, (40, 40, 40), -1)
        cv2.circle(f1, (345, 220), 7, (40, 40, 40), -1)

        f2 = bg.copy()
        cv2.ellipse(f2, (325, 240), (72, 95), 0, 0, 360, (145, 175, 210), -1)
        cv2.circle(f2, (300, 220), 7, (40, 40, 40), -1)
        cv2.circle(f2, (350, 220), 7, (40, 40, 40), -1)

        detector.analyze(f1, [248, 145, 392, 335])
        live_res = detector.analyze(f2, [253, 145, 397, 335])
        self.assertFalse(live_res.spoof_suspected)
        self.assertLess(live_res.held_card_coupling, 0.35)

        # Simulated handheld phone photo with crisp rectangular bezel & moving card border
        detector.reset()
        phone1 = bg.copy()
        cv2.rectangle(phone1, (205, 95), (435, 385), (15, 15, 20), -1)
        cv2.rectangle(phone1, (215, 105), (425, 375), (210, 220, 245), -1)
        cv2.ellipse(phone1, (320, 240), (72, 95), 0, 0, 360, (150, 175, 225), -1)
        cv2.circle(phone1, (295, 220), 7, (40, 40, 40), -1)
        cv2.circle(phone1, (345, 220), 7, (40, 40, 40), -1)
        cv2.ellipse(phone1, (320, 275), (18, 5), 0, 0, 360, (90, 90, 160), -1)

        phone2 = bg.copy()
        cv2.rectangle(phone2, (214, 98), (444, 388), (15, 15, 20), -1)
        cv2.rectangle(phone2, (224, 108), (434, 378), (210, 220, 245), -1)
        cv2.ellipse(phone2, (329, 243), (72, 95), 0, 0, 360, (150, 175, 225), -1)
        cv2.circle(phone2, (304, 223), 7, (40, 40, 40), -1)
        cv2.circle(phone2, (354, 223), 7, (40, 40, 40), -1)
        cv2.ellipse(phone2, (329, 278), (18, 5), 0, 0, 360, (90, 90, 160), -1)

        detector.analyze(phone1, [248, 145, 392, 335])
        phone_res = detector.analyze(phone2, [257, 148, 401, 338])
        self.assertGreater(phone_res.enclosed_bezel_score, 0.65)
        self.assertGreater(phone_res.held_card_coupling, 0.60)
        self.assertTrue(phone_res.spoof_suspected)

    def test_liveness_challenge_blocks_static_photo_and_unlocks_only_on_real_action(self) -> None:
        base = FacialGeometry(
            ear_left=0.34,
            ear_right=0.35,
            ear_mean=0.345,
            eye_brightness=110.0,
            yaw_ratio=0.0,
            pitch_ratio=0.52,
            face_center=(320.0, 240.0),
            face_width=150.0,
            used_106=True,
        )

        # 1. Blink verification + rejection of finger darkening over eye
        tracker = LivenessChallengeTracker(timeout_seconds=1.5)
        tracker.start(base, forced_action="blink", now=10.0)
        darkened = FacialGeometry(0.15, 0.15, 0.15, 30.0, 0.0, 0.52, (320.0, 240.0), 150.0, used_106=True)
        step_dark = tracker.update(darkened, now=10.2)
        self.assertFalse(step_dark.passed)

        dipped = FacialGeometry(0.16, 0.16, 0.16, 108.0, 0.0, 0.52, (320.0, 240.0), 150.0, used_106=True)
        reopen = FacialGeometry(0.34, 0.34, 0.34, 110.0, 0.0, 0.52, (320.0, 240.0), 150.0, used_106=True)
        self.assertFalse(tracker.update(dipped, now=10.4).passed)
        self.assertTrue(tracker.update(reopen, now=10.6).passed)

        # 2. Rotating flat photo leaves yaw_ratio constant and times out; real 3D turn passes
        tracker_turn = LivenessChallengeTracker(timeout_seconds=1.0)
        tracker_turn.start(base, forced_action="turn_side", now=20.0)
        flat_tilt = FacialGeometry(0.34, 0.34, 0.34, 110.0, 0.02, 0.52, (322.0, 240.0), 145.0, used_106=True)
        self.assertFalse(tracker_turn.update(flat_tilt, now=20.5).passed)
        step_timeout = tracker_turn.update(flat_tilt, now=21.2)
        self.assertFalse(step_timeout.passed)
        self.assertTrue(step_timeout.failed)

        tracker_turn2 = LivenessChallengeTracker(timeout_seconds=5.0)
        tracker_turn2.start(base, forced_action="turn_side", now=30.0)
        real_turn = FacialGeometry(0.33, 0.33, 0.33, 110.0, 0.19, 0.52, (322.0, 240.0), 148.0, used_106=True)
        self.assertFalse(tracker_turn2.update(real_turn, now=30.2).passed)
        self.assertTrue(tracker_turn2.update(real_turn, now=30.4).passed)

    @override_settings(VORTEX_SECURITY_ENABLED=True, VORTEX_LOCK_ON_STARTUP=True)
    def test_guardian_blocks_static_image_and_unlocks_only_after_challenge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            owner_vec = l2_normalize(np.ones(512, dtype=np.float32))
            np.save(data_dir / "faceprint.npy", owner_vec)

            guardian = SecurityGuardianService(data_dir=data_dir)
            guardian.start = lambda: None  # type: ignore[method-assign]
            self.assertEqual(guardian.state, "LOCKED")

            frame = np.full((480, 640, 3), 120, dtype=np.uint8)
            kps5 = np.array([[290, 210], [350, 210], [320, 245], [295, 290], [345, 290]], dtype=np.float32)
            match_owner = FaceMatchResult(
                matched=True,
                score=0.82,
                best_template_score=0.82,
                top_k_score=0.82,
                centroid_score=0.82,
                face_detected=True,
                det_score=0.95,
                sharpness=50.0,
                frontal_score=0.92,
                bbox=[240, 140, 400, 340],
                landmarks_5=kps5,
            )
            fast_face = DetectedFace(
                bbox=np.array([240, 140, 400, 340], dtype=np.float32),
                det_score=0.95,
                landmarks=kps5,
                area=160 * 200,
                sharpness=50.0,
                brightness=120.0,
                frontal_score=0.92,
            )
            static_geom = FacialGeometry(0.34, 0.34, 0.34, 110.0, 0.0, 0.52, (320.0, 240.0), 160.0, used_106=True)

            with (
                patch.object(guardian.engine, "match_frame", return_value=match_owner),
                patch.object(guardian.engine, "detect_fast_face", return_value=fast_face),
                patch.object(guardian.engine, "extract_facial_geometry", return_value=static_geom),
            ):
                # Frame 1 initiates challenge; stays LOCKED!
                guardian.evaluate_frame(frame, now=100.0)
                self.assertEqual(guardian.state, "LOCKED")
                self.assertTrue(guardian.liveness_challenge.active)
                action = guardian.liveness_challenge.action

                # Repeated motionless photo frames NEVER unlock
                guardian.evaluate_frame(frame, now=100.4)
                guardian.evaluate_frame(frame, now=100.8)
                self.assertEqual(guardian.state, "LOCKED")

            # Now simulate genuine live response matching whichever random action was issued
            if action == "blink":
                seq = [
                    FacialGeometry(0.14, 0.14, 0.14, 108.0, 0.0, 0.52, (320.0, 240.0), 160.0, used_106=True),
                    FacialGeometry(0.34, 0.34, 0.34, 110.0, 0.0, 0.52, (320.0, 240.0), 160.0, used_106=True),
                ]
            elif action == "turn_side":
                g = FacialGeometry(0.34, 0.34, 0.34, 110.0, 0.20, 0.52, (320.0, 240.0), 160.0, used_106=True)
                seq = [g, g]
            else:
                g = FacialGeometry(0.34, 0.34, 0.34, 110.0, 0.0, 0.68, (320.0, 240.0), 160.0, used_106=True)
                seq = [g, g]

            with (
                patch.object(guardian.engine, "match_frame", return_value=match_owner),
                patch.object(guardian.engine, "detect_fast_face", return_value=fast_face),
                patch.object(guardian.engine, "extract_facial_geometry", side_effect=seq),
            ):
                guardian.evaluate_frame(frame, now=101.0)
                guardian.evaluate_frame(frame, now=101.2)
                self.assertEqual(guardian.state, "UNLOCKED")
                self.assertIn("Liveness + Face verified", guardian.last_message)

            # Verify live camera overlay horizontally mirrors the frame + face bbox while keeping HUD readable
            asym = np.zeros((240, 320, 3), dtype=np.uint8)
            cv2.rectangle(asym, (30, 170), (75, 220), (0, 255, 0), -1)  # green square on raw left side
            jpg_mirrored = guardian._render_overlay_jpeg(asym, None, "absent", "UNLOCKED", mirror=True)
            decoded = cv2.imdecode(np.frombuffer(jpg_mirrored, dtype=np.uint8), cv2.IMREAD_COLOR)
            self.assertIsNotNone(decoded)
            # Mirrored: raw x=[30..75] sits at x=[244..289] on the right side
            right_patch = decoded[175:215, 250:284, 1].mean()
            left_patch = decoded[175:215, 35:70, 1].mean()
            self.assertGreater(float(right_patch), 200.0)
            self.assertLess(float(left_patch), 20.0)


class AdvancedUpgradeTests(TestCase):
    @staticmethod
    def _build_text_image(text: str = "VORTEX SAVE 2026") -> Image.Image:
        img = Image.new("RGB", (420, 120), color=(255, 255, 255))
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("arial.ttf", 34)
        except Exception:
            font = ImageFont.load_default()
        draw.text((24, 38), text, fill=(10, 10, 10), font=font)
        return img

    def test_windows_ocr_screen_observer_and_ocr_click_fallback(self) -> None:
        img = self._build_text_image("VORTEX SAVE 2026")
        with tempfile.TemporaryDirectory() as tmp:
            png_path = Path(tmp) / "ocr_probe.png"
            img.save(png_path)
            ocr = run_windows_ocr(png_path, include_words=True)
            self.assertIn("SAVE", ocr.get("ocr_text", "").upper())
            self.assertTrue(len(ocr.get("words", [])) >= 1)

            with (
                patch("PIL.ImageGrab.grab", return_value=img),
                patch("assistant_api.tools.screen_observer.run_windows_ocr", return_value=ocr),
            ):
                center = DesktopInputControlTool()._find_ocr_target_center("Save")
                self.assertIsNotNone(center)
                assert center is not None
                self.assertEqual(center[2].upper(), "SAVE")
                self.assertTrue(0 <= center[0] <= 420 and 0 <= center[1] <= 120)

            with (
                patch.object(ScreenObserverTool, "_capture_screenshot", return_value=str(png_path)),
                patch("assistant_api.tools.screen_observer.get_foreground_uia_controls", return_value=["Button: Save"]),
                patch("assistant_api.tools.screen_observer.analyze_image_with_ollama_vision", return_value="Save button visible."),
            ):
                result = ScreenObserverTool().run("what's on my screen right now")
                self.assertTrue(result.success)
                payload = result.data[0]
                self.assertIn("SAVE", payload["ocr_text"].upper())
                self.assertEqual(payload["visible_controls"], ["Button: Save"])
                self.assertEqual(payload["vision_analysis"], "Save button visible.")

    def test_document_reader_docx_pdf_and_sensitive_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            docx_path = root / "notes.docx"
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/word/2006/main">'
                    "<w:body><w:p><w:r><w:t>Hello Vortex DOCX</w:t></w:r></w:p></w:body></w:document>",
                )

            pdf_path = root / "brief.pdf"
            compressed = zlib.compress(b"BT (Hello Vortex PDF) Tj ET")
            pdf_bytes = (
                b"%PDF-1.4\n1 0 obj<< /Length "
                + str(len(compressed)).encode("ascii")
                + b" /Filter /FlateDecode >>\nstream\n"
                + compressed
                + b"\nendstream\nendobj\n%%EOF"
            )
            pdf_path.write_bytes(pdf_bytes)

            secret_path = root / "security_config.json"
            secret_path.write_text('{"pin_hash":"secret"}', encoding="utf-8")

            reader = DocumentReaderTool()
            with patch("assistant_api.tools.document_reader._approved_roots", return_value=[root.resolve()]):
                res_docx = reader.run(f"read {docx_path}")
                self.assertTrue(res_docx.success)
                self.assertIn("Hello Vortex DOCX", res_docx.data[0]["content"])

                res_pdf = reader.run(f"read {pdf_path}")
                self.assertTrue(res_pdf.success)
                self.assertIn("Hello Vortex PDF", res_pdf.data[0]["content"])

                res_blocked = reader.run(f"read {secret_path}")
                self.assertFalse(res_blocked.success)
                self.assertIn("blocked", res_blocked.summary.lower())

    @override_settings(VORTEX_SECURITY_ENABLED=False)
    def test_proactive_reminders_battery_and_api(self) -> None:
        parsed = parse_reminder_request("Remind me in 2 hours to submit report", now_ts=1000.0)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertIn("submit report", parsed[0].lower())
        self.assertAlmostEqual(parsed[1], 8200.0, places=1)

        with tempfile.TemporaryDirectory() as tmp:
            engine = ProactiveEngine(data_dir=Path(tmp))
            now_base = 1000.0
            with patch("time.time", return_value=now_base):
                item = engine.add_reminder("Exam revision", now_base + 7200.0, "12:00 PM")

            pre = engine.tick(now_ts=now_base + 7200.0 - 600.0)
            self.assertTrue(any(ev.kind == "reminder_prewarn" for ev in pre))

            with patch("time.time", return_value=now_base + 120.0):
                briefing = engine.trigger_unlock_briefing(away_seconds=180.0, owner_name="Varchasva")
                # Briefing uses wall trigger vs time.time() or upcoming within 6h
                self.assertIsNotNone(briefing)

            due = engine.tick(now_ts=now_base + 7205.0, battery_percent=12, ac_plugged=False)
            kinds = {ev.kind for ev in due}
            self.assertIn("reminder_due", kinds)
            self.assertIn("battery_low", kinds)
            self.assertTrue(engine.delete_reminder(item.id))

        client = APIClient()
        with tempfile.TemporaryDirectory() as tmp:
            isolated = ProactiveEngine(data_dir=Path(tmp))
            with patch("assistant_api.views.get_proactive_engine", return_value=isolated):
                post_res = client.post(
                    "/api/proactive/reminders/",
                    data={"message": "Remind me in 25 minutes to take break"},
                    format="json",
                )
                self.assertEqual(post_res.status_code, 201)
                rem_id = post_res.data["reminder"]["id"]

                list_res = client.get("/api/proactive/reminders/")
                self.assertEqual(list_res.status_code, 200)
                self.assertEqual(len(list_res.data["reminders"]), 1)

                del_res = client.delete(f"/api/proactive/reminders/{rem_id}/")
                self.assertEqual(del_res.status_code, 200)

    def test_workflow_tool_and_task_planner(self) -> None:
        list_res = WorkflowTool().run("list workflows")
        self.assertTrue(list_res.success)
        names = [w["name"] for w in list_res.data[0]["workflows"]]
        self.assertIn("focus_mode", names)
        self.assertIn("study_mode", names)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            src_workflows = Path(__file__).resolve().parents[2] / "data" / "workflows"
            shutil.copytree(src_workflows, tmp_root / "data" / "workflows")
            with (
                override_settings(REPO_ROOT=tmp_root),
                patch("assistant_api.tools.workflow_tool.DesktopAppControlTool.run") as mock_app,
                patch("assistant_api.tools.workflow_tool.SystemControlTool.run") as mock_sys,
                patch("assistant_api.tools.workflow_tool.SystemHealthTool.run") as mock_health,
            ):
                mock_app.return_value = WorkflowTool().run("list workflows")
                mock_sys.return_value = WorkflowTool().run("list workflows")
                mock_health.return_value = WorkflowTool().run("list workflows")
                run_res = WorkflowTool().run("start focus mode")
                self.assertTrue(run_res.success)
                self.assertEqual(run_res.data[0]["workflow"], "focus_mode")

        registry = ToolRegistry()
        plan = TaskPlanner().plan(
            "Open Notepad and then check RAM",
            choose_tools_fn=registry.choose_tools,
            policy_eval_fn=lambda q, t: registry.executor.policy.evaluate(query=q, tool_name=t).requires_confirmation,
        )
        self.assertEqual(len(plan.steps), 2)
        self.assertEqual(plan.steps[0].tool_name, "desktop_app_control")
        self.assertEqual(plan.steps[1].tool_name, "system_health")

    def test_policy_confirmation_approve_and_cancel_flow(self) -> None:
        service = AssistantService()
        with patch.object(
            service.tool_registry.desktop_input_control,
            "run",
            side_effect=lambda q: WorkflowTool().run("list workflows"),
        ):
            paused = service.build_reply(
                user_text="click send message",
                history=[],
                user_id="test-owner",
                conversation_id=None,
                memory_enabled=False,
            )
            self.assertEqual(paused.source, "policy_confirmation")
            self.assertIsNotNone(paused.confirmation_pending)

            confirmed = service.build_reply(
                user_text="confirm",
                history=[],
                user_id="test-owner",
                conversation_id=None,
                memory_enabled=False,
            )
            self.assertEqual(confirmed.source, "tool_confirmed")

            paused2 = service.build_reply(
                user_text="click send email",
                history=[],
                user_id="test-owner",
                conversation_id=None,
                memory_enabled=False,
            )
            self.assertEqual(paused2.source, "policy_confirmation")
            cancelled = service.build_reply(
                user_text="cancel",
                history=[],
                user_id="test-owner",
                conversation_id=None,
                memory_enabled=False,
            )
            self.assertEqual(cancelled.source, "policy_cancelled")

    @override_settings(VORTEX_SECURITY_ENABLED=False)
    def test_chat_stream_endpoint_emits_ndjson(self) -> None:
        class _FakeProvider:
            name = "ollama"

            def generate(self, system_prompt: str, prompt: str) -> str:
                return "Hello owner!"

            def generate_stream(self, system_prompt: str, prompt: str):
                yield "Hello "
                yield "owner!"

        fake_service = AssistantService()
        fake_service.provider = _FakeProvider()

        client = APIClient()
        with patch("assistant_api.views.get_assistant_service", return_value=fake_service):
            res = client.post(
                "/api/chat/stream/",
                data={"message": "Explain photosynthesis briefly", "memory_enabled": False},
                format="json",
            )
            self.assertEqual(res.status_code, 200)
            self.assertIn("application/x-ndjson", res["Content-Type"])
            body = b"".join(res.streaming_content).decode("utf-8")
            events = [json.loads(line) for line in body.splitlines() if line.strip()]
            types = [ev["type"] for ev in events]
            self.assertIn("start", types)
            self.assertEqual([ev["text"] for ev in events if ev["type"] == "delta"], ["Hello ", "owner!"])
            done_event = [ev for ev in events if ev["type"] == "done"][-1]
            self.assertEqual(done_event["payload"]["assistant_message"]["content"], "Hello owner!")

    @override_settings(VORTEX_SECURITY_ENABLED=False)
    def test_mic_status_unmute_and_muted_enrollment_diagnostics(self) -> None:
        from assistant_api.speech_guard import VoiceIdentityService

        with tempfile.TemporaryDirectory() as tmp:
            svc = VoiceIdentityService(data_dir=Path(tmp))
            with patch(
                "assistant_api.speech_guard.get_windows_mic_status",
                return_value={"supported": True, "muted": True, "volume_percent": 81.6},
            ):
                ok, detail, _ = svc.enroll_sample(np.zeros(32000, dtype=np.float32))
                self.assertFalse(ok)
                self.assertIn("No clear voice detected", detail)
                self.assertIn("MUTED", detail)

        client = APIClient()
        with (
            patch(
                "assistant_api.views.get_windows_mic_status",
                return_value={"supported": True, "muted": True, "volume_percent": 81.6},
            ),
            patch(
                "assistant_api.views.unmute_windows_mic",
                return_value={"supported": True, "muted": False, "volume_percent": 81.6},
            ),
        ):
            st = client.get("/api/speech/mic/status/")
            self.assertEqual(st.status_code, 200)
            self.assertTrue(st.data["muted"])

            unm = client.post("/api/speech/mic/unmute/", {}, format="json")
            self.assertEqual(unm.status_code, 200)
            self.assertTrue(unm.data["ok"])
            self.assertFalse(unm.data["mic"]["muted"])

    @override_settings(VORTEX_SECURITY_ENABLED=False, VORTEX_TOOLS_ENABLED=True)
    def test_chat_stream_emits_tool_activity_events(self) -> None:
        from assistant_api.tools.base import ToolResult

        fake_service = AssistantService()
        fake_service.provider = None

        fake_result = ToolResult(
            name="web_search",
            success=True,
            summary="Tesla shares trade near $361.",
            data=[{"title": "Tesla Quote", "url": "https://finance.yahoo.com/quote/TSLA"}],
        )

        client = APIClient()
        with (
            patch("assistant_api.views.get_assistant_service", return_value=fake_service),
            patch.object(fake_service.tool_registry, "choose_tools", return_value=["web_search"]),
            patch.object(fake_service.tool_registry, "_run_tool_guarded", return_value=fake_result),
        ):
            res = client.post(
                "/api/chat/stream/",
                data={"message": "Search Tesla stock price today", "memory_enabled": False},
                format="json",
            )
            self.assertEqual(res.status_code, 200)
            body = b"".join(res.streaming_content).decode("utf-8")
            events = [json.loads(line) for line in body.splitlines() if line.strip()]
            activities = [ev for ev in events if ev.get("type") == "activity"]
            phases = [ev.get("phase") for ev in activities]
            self.assertIn("thinking", phases)
            self.assertIn("plan", phases)
            self.assertIn("tool_start", phases)
            self.assertIn("tool_done", phases)
            start_ev = next(ev for ev in activities if ev.get("phase") == "tool_start")
            self.assertEqual(start_ev["form"], "search")
            self.assertEqual(start_ev["kind"], "web")
            done_ev = next(ev for ev in activities if ev.get("phase") == "tool_done")
            self.assertTrue(done_ev["success"])
            self.assertEqual(done_ev["sources"][0]["url"], "https://finance.yahoo.com/quote/TSLA")

    def test_open_app_maximizes_minimized_existing_window_and_recognizes_antigravity(self) -> None:
        from assistant_api.tools.desktop_app_control import DesktopAppControlTool, resolve_known_app_name

        tool = DesktopAppControlTool()
        self.assertEqual(tool._detect_app("open antigravity"), "antigravity")
        self.assertEqual(tool._detect_app("open anti gravity"), "antigravity")

        with (
            patch(
                "assistant_api.tools.desktop_app_control.find_matching_window",
                return_value={
                    "hwnd": 99901,
                    "title": "V.O.R.T.E.X - Antigravity IDE",
                    "pid": 1234,
                    "exe": "Antigravity IDE.exe",
                    "is_minimized": True,
                    "is_maximized": False,
                },
            ) as mk_find,
            patch(
                "assistant_api.tools.desktop_app_control.bring_window_to_front",
                return_value=(True, True),
            ) as mk_front,
            patch("assistant_api.tools.desktop_app_control.subprocess.Popen") as mk_popen,
        ):
            res = tool.run("open antigravity")
            self.assertTrue(res.success)
            self.assertEqual(res.data[0]["status"], "maximized_existing")
            self.assertTrue(res.data[0]["was_minimized"])
            mk_find.assert_called_once()
            mk_front.assert_called_once_with(99901, maximize=True)
            mk_popen.assert_not_called()

        with (
            patch("assistant_api.tools.desktop_app_control.find_matching_window", return_value=None),
            patch(
                "assistant_api.tools.desktop_app_control._get_start_menu_shortcuts",
                return_value=[("antigravity", Path("C:/Fake/Antigravity.lnk"))],
            ),
            patch("assistant_api.tools.desktop_app_control.subprocess.Popen") as mk_popen_launch,
        ):
            self.assertEqual(resolve_known_app_name("anti gravity"), "antigravity")
            res_launch = tool.run("open antigravity")
            self.assertTrue(res_launch.success)
            mk_popen_launch.assert_called_once()

    def test_always_on_speech_small_rescue_recovers_antigravity_from_mangled_tiny_decode(self) -> None:
        import io
        import wave

        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            t = np.linspace(0, 1.4, 22400, endpoint=False, dtype=np.float32)
            wf.writeframes((np.sin(2 * np.pi * 210 * t) * 0.12 * 32767).astype(np.int16).tobytes())

        class TinyMangledSeg:
            text = "Open and dig it every day"
            no_speech_prob = 0.04
            avg_logprob = -0.78

        class SmallRescuedSeg:
            text = "Open Antigravity"
            no_speech_prob = 0.02
            avg_logprob = -0.24

        class FakeInfo:
            language = "en"
            duration = 1.4

        class TinyFakeModel:
            def transcribe(self, *args, **kwargs):
                self.last_kwargs = kwargs
                return [TinyMangledSeg()], FakeInfo()

        class SmallFakeModel:
            def transcribe(self, *args, **kwargs):
                self.last_kwargs = kwargs
                return [SmallRescuedSeg()], FakeInfo()

        always_on = AlwaysOnSpeechService()
        tiny_m = TinyFakeModel()
        small_m = SmallFakeModel()
        always_on._model = tiny_m
        always_on._rescue_model = small_m

        with patch.object(always_on.voice_id, "verify_speaker", return_value=(True, 0.92)):
            out = always_on.process_passive_audio(
                audio_bytes=buf.getvalue(),
                language_hint="hinglish",
                listen_mode="smart",
            )
            self.assertTrue(out["accepted"])
            self.assertEqual(out["command"], "Open Antigravity")
            self.assertIn("Antigravity", small_m.last_kwargs.get("hotwords", ""))

    def test_close_app_with_trailing_open_clause_and_conversational_feedback_guard(self) -> None:
        from assistant_api.tools.desktop_app_control import DesktopAppControlTool
        from assistant_api.tools.registry import ToolRegistry

        tool = DesktopAppControlTool()
        self.assertEqual(tool._detect_action("close chrome, browser, which is open"), "close")
        self.assertEqual(tool._detect_app("close chrome, browser, which is open"), "chrome")
        self.assertEqual(tool._detect_action("open chrome"), "open")

        reg = ToolRegistry()
        self.assertEqual(reg.choose_tools("I told you to close it, you open it again."), [])
        self.assertEqual(reg.choose_tools("do you have any llm?"), [])
        self.assertEqual(reg.choose_tools("why did you open chrome?"), [])
        self.assertEqual(reg.choose_tools("close chrome, browser, which is open"), ["desktop_app_control"])
        self.assertEqual(reg.choose_tools("What is the price of Tesla stock today?"), ["financial_data", "web_search"])

        svc = AssistantService()
        resolved = svc._resolve_pronoun_command(
            "close it",
            [
                {"role": "user", "content": "open chrome"},
                {"role": "assistant", "content": "chrome is open now."},
            ],
        )
        self.assertEqual(resolved, "close chrome")

        class FakeHealthProvider:
            name = "ollama"

            def check_health(self, timeout: float = 0.7):
                return {"online": True, "provider": "ollama", "model": "llama3.2:3b"}

        svc.provider = FakeHealthProvider()
        client = APIClient()
        with patch("assistant_api.views.get_assistant_service", return_value=svc):
            health_res = client.get("/api/health/")
            self.assertEqual(health_res.status_code, 200)
            self.assertTrue(health_res.data["llm_online"])
            self.assertEqual(health_res.data["llm_model"], "llama3.2:3b")

    def test_whisper_hallucination_substrings_and_shrome_normalization(self) -> None:
        from assistant_api.speech_guard import _normalize_spoken_command, is_whisper_hallucination, parse_directed_utterance
        from assistant_api.tools.desktop_app_control import DesktopAppControlTool

        for phrase in (
            "Thanks for watching, see you in the next video.",
            "Thank you for watching!",
            "Like and subscribe to my channel",
            "hello hello hello hello hello hello",
        ):
            self.assertTrue(is_whisper_hallucination(phrase), phrase)
            parsed = parse_directed_utterance(phrase, in_followup_window=True)
            self.assertFalse(parsed.accepted, phrase)
            self.assertEqual(parsed.reason, "empty_or_filler")

        self.assertEqual(_normalize_spoken_command("Open shrome. Open shrome."), "Open Chrome.")
        self.assertEqual(_normalize_spoken_command("open, Brave Bowser"), "open Brave Browser")
        self.assertTrue(is_whisper_hallucination("Chrome, Antigravity, VS Code"))
        self.assertFalse(parse_directed_utterance("Chrome, Antigravity, VS Code", in_followup_window=True).accepted)

        polite_brave = parse_directed_utterance("I want you to open, Brave Bowser.", in_followup_window=False)
        self.assertTrue(polite_brave.accepted)
        self.assertEqual(_normalize_spoken_command(polite_brave.command), "open Brave Browser")
        self.assertFalse(parse_directed_utterance("I told you to close it, you open it again.", in_followup_window=False).accepted)

        ok_browser = parse_directed_utterance("Ok, open the browser 3 times", in_followup_window=False)
        self.assertTrue(ok_browser.accepted)
        self.assertEqual(ok_browser.command, "open the browser 3 times")

        human_q = parse_directed_utterance("Ok, how are you?", in_followup_window=False)
        self.assertTrue(human_q.accepted)
        human_q2 = parse_directed_utterance("Tell me how quantum computers work", in_followup_window=False)
        self.assertTrue(human_q2.accepted)
        for direct_q in [
            "What can you do?",
            "Who made you?",
            "Can you help me?",
            "Can you hear me?",
            "Are you listening?",
            "Why isn't Vortex talking?",
            "What can Vortex do?",
            "What is Python?",
        ]:
            parsed_q = parse_directed_utterance(direct_q, in_followup_window=False, allow_direct_commands=True)
            self.assertTrue(parsed_q.accepted, f"Should accept conversational question: {direct_q}")

        with override_settings(VORTEX_SECURITY_ENABLED=False):
            client = APIClient()
            fu = client.post("/api/speech/followup/", {"seconds": 22}, format="json")
            self.assertEqual(fu.status_code, 200)
            self.assertTrue(fu.json()["ok"])
            self.assertTrue(fu.json()["followup_active"])
            self.assertGreaterEqual(fu.json()["followup_seconds_remaining"], 18.0)

        tool = DesktopAppControlTool()
        self.assertEqual(tool._detect_app("open shrome"), "chrome")
        self.assertEqual(tool._detect_app("open Brave Bowser"), "brave")
        self.assertEqual(tool._detect_app("open the browser 3 times"), "chrome")
        self.assertEqual(tool._detect_app("open Edge browser"), "edge")
        self.assertEqual(tool._extract_target_name("open the browser 3 times", "open"), "chrome")
        pronoun_res = tool.run("open it again")
        self.assertFalse(pronoun_res.success)
        self.assertIn("Please specify the app name", pronoun_res.summary)

    def test_legacy_voiceprint_softened_when_camera_confirms_owner_and_empty_rescue(self) -> None:
        import io
        import wave
        from assistant_api.speech_guard import AlwaysOnSpeechService, VoiceIdentityService

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ref = np.zeros(256, dtype=np.float32)
            ref[0] = 1.0
            np.save(tmp_path / "voiceprint.npy", ref)
            svc = VoiceIdentityService(data_dir=tmp_path)
            probe_vec = np.zeros(256, dtype=np.float32)
            probe_vec[0] = 0.41
            probe_vec[1] = float(np.sqrt(1.0 - 0.41 ** 2))
            with patch.object(svc, "embed_audio", return_value=probe_vec):
                ok_owner, score = svc.verify_speaker(np.ones(16000, dtype=np.float32) * 0.05, 1.0, camera_presence="owner")
                ok_stranger, _ = svc.verify_speaker(np.ones(16000, dtype=np.float32) * 0.05, 1.0, camera_presence="none")
                self.assertAlmostEqual(score, 0.41, places=2)
                self.assertTrue(ok_owner)
                self.assertFalse(ok_stranger)

        # Verify empty/hallucinated tiny pass triggers small rescue without dropping command
        t = np.linspace(0, 1.0, 16000, dtype=np.float32)
        wave_arr = (0.04 * np.sin(2 * np.pi * 220 * t) * 32767).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(wave_arr.tobytes())

        class EmptyTinySeg:
            text = "Thanks for watching, see you in the next video."
            no_speech_prob = 0.1
            avg_logprob = -0.3

        class ChromeRescuedSeg:
            text = "Open shrome"
            no_speech_prob = 0.02
            avg_logprob = -0.25

        class FakeInfo:
            language = "en"
            duration = 1.0

        class TinyHallucModel:
            def transcribe(self, *args, **kwargs):
                return [EmptyTinySeg()], FakeInfo()

        class SmallChromeModel:
            def transcribe(self, *args, **kwargs):
                return [ChromeRescuedSeg()], FakeInfo()

        always_on = AlwaysOnSpeechService()
        always_on._model = TinyHallucModel()
        always_on._rescue_model = SmallChromeModel()
        with patch.object(always_on.voice_id, "verify_speaker", return_value=(True, 0.75)):
            out = always_on.process_passive_audio(
                audio_bytes=buf.getvalue(),
                language_hint="hinglish",
                listen_mode="smart",
                camera_presence="owner",
            )
            self.assertTrue(out["accepted"])
            self.assertEqual(out["command"], "Open Chrome")

    def test_continuous_guard_no_false_away_while_owner_still_or_brief_miss(self) -> None:
        from assistant_api.security import SecurityGuardianService
        from vortex.core.face_engine import FaceMatchResult
        from vortex.core.liveness import FacialGeometry, PassiveSpoofResult

        with tempfile.TemporaryDirectory() as tmp:
            guardian = SecurityGuardianService(data_dir=Path(tmp))
            guardian.state = "UNLOCKED"
            guardian.config.continuous_guard_enabled = True
            guardian.config.absence_lock_seconds = 8.0
            guardian.config.strict_liveness = True
            guardian.last_owner_seen_at = 100.0
            guardian.presence_status = "owner"
            guardian._frozen_streak = 0

            frame = np.full((240, 320, 3), 120, dtype=np.uint8)
            match_owner = FaceMatchResult(
                matched=True,
                score=0.72,
                best_template_score=0.72,
                top_k_score=0.72,
                centroid_score=0.72,
                face_detected=True,
                det_score=0.95,
                sharpness=50.0,
                frontal_score=0.92,
                bbox=[80, 60, 200, 200],
            )
            match_miss = FaceMatchResult(matched=False, score=0.0, best_template_score=0.0, top_k_score=0.0, centroid_score=0.0, face_detected=False)
            static_geom = FacialGeometry(0.34, 0.34, 0.34, 110.0, 0.0, 0.52, (140.0, 130.0), 120.0, used_106=True)

            with (
                patch.object(guardian.engine, "has_enrolled_face", return_value=True),
                patch.object(guardian.spoof_detector, "analyze", return_value=PassiveSpoofResult(False, 0.0, 0.0, 0.0, 0.0)),
                patch.object(guardian.engine, "extract_facial_geometry", return_value=static_geom),
            ):
                # Motionless owner looking at screen 45s+ still keeps owner presence fresh (not false 'owner away')
                guardian._unlocked_static_since = 50.0
                with patch.object(guardian.engine, "match_frame", return_value=match_owner):
                    guardian.evaluate_frame(frame, now=100.5)
                    self.assertEqual(guardian.presence_status, "owner")
                    self.assertAlmostEqual(guardian.last_owner_seen_at, 100.5, places=2)
                    self.assertFalse(guardian._absence_warned)

                # Brief 0.9s transient miss keeps stable 'owner' presence without yellow flicker
                with patch.object(guardian.engine, "match_frame", return_value=match_miss):
                    guardian.evaluate_frame(frame, now=101.4)
                    self.assertEqual(guardian.presence_status, "owner")

                # Genuine absence >= 1.6s marks absent and locks cleanly after 8s
                with patch.object(guardian.engine, "match_frame", return_value=match_miss):
                    guardian.evaluate_frame(frame, now=102.5)
                    self.assertEqual(guardian.presence_status, "absent")
                    guardian.evaluate_frame(frame, now=106.0)
                    self.assertTrue(guardian._absence_warned)
                    guardian.evaluate_frame(frame, now=109.0)
                    self.assertEqual(guardian.state, "LOCKED")
                    self.assertEqual(guardian.lock_reason, "owner_absent")

    @override_settings(VORTEX_SECURITY_ENABLED=False)
    def test_roamies_parity_focus_skills_jobs_diagrams_snooze_and_region_ask(self) -> None:
        from assistant_api.policy import Phase1Policy
        from assistant_api.proactive import ProactiveEngine
        from assistant_api.tools.visual_sketch import VisualSketchTool
        from assistant_api.workspace_features import ScheduledJobStore, SkillLibrary

        # 1. Protected apps / sensitive secret path safety blocklist
        pol = Phase1Policy()
        self.assertFalse(pol.evaluate(query="open 1password and type master", tool_name="desktop_app_control").allowed)
        self.assertFalse(pol.evaluate(query="read ~/.ssh/id_rsa", tool_name="document_reader").allowed)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)

            # 2. Active distraction-policing focus mode + repeat/snooze reminders
            pe = ProactiveEngine(data_dir=tmp_dir)
            st = pe.start_focus_block(minutes=25.0, task="Exam revision", now_ts=1000.0)
            self.assertTrue(st["active"])
            e1 = pe.tick(now_ts=1020.0, foreground_window={"title": "YouTube - Music", "app": "chrome.exe"})
            self.assertEqual([e for e in e1 if e.kind == "focus_nudge"], [])  # waits for 2 checks
            e2 = pe.tick(now_ts=1040.0, foreground_window={"title": "YouTube - Music", "app": "chrome.exe"})
            self.assertEqual(len([e for e in e2 if e.kind == "focus_nudge"]), 1)

            rem = pe.add_reminder("Drink water", trigger_at=2000.0, due_label="10:00 AM", repeat="daily")
            fired = pe.tick(now_ts=2001.0)
            self.assertTrue(any(e.kind == "reminder_due" and e.meta.get("reminder_id") == rem.id for e in fired))
            # Daily reminder reschedules itself instead of expiring
            next_items = pe.list_reminders(include_fired=False)
            self.assertEqual(len(next_items), 1)
            self.assertGreater(next_items[0].trigger_at, 2001.0)
            snoozed = pe.snooze_reminder(rem.id, minutes=15.0)
            self.assertIsNotNone(snoozed)

            # 3. SKILL.md library redacts secrets and blocks destructive steps
            lib = SkillLibrary(data_dir=tmp_dir)
            saved = lib.save_skill(
                name="API Deploy",
                description="Deploy app with key sk-abcdef1234567890abcdef",
                steps="Run build then upload using Bearer secret_token_1234567890.",
            )
            self.assertIn("[REDACTED_KEY]", saved["description"])
            self.assertIn("[REDACTED]", saved["steps"])
            self.assertEqual(len(lib.list_skills()), 1)
            with self.assertRaises(ValueError):
                lib.save_skill(name="Bad", description="wipe", steps="rm -rf /")

            # 4. Scheduled routines catch-up tick
            jobs = ScheduledJobStore(data_dir=tmp_dir)
            jobs.add_job(title="Daily digest", brief="Summarize AI news", due_ts=500.0, repeat="daily")
            due = jobs.run_due_jobs(now_ts=1000.0, launch_workers=False)
            self.assertEqual(len(due), 1)
            self.assertGreater(jobs.list_jobs()[0]["due_ts"], 1000.0)

        # 5. Visual diagram & live OCR screen annotation ring
        sketch = VisualSketchTool()
        model_res = sketch.run("draw a 3D model of an atom")
        self.assertTrue(model_res.success)
        self.assertEqual(model_res.data[0]["diagram"]["kind"], "model")

        with (
            patch("assistant_api.tools.visual_sketch.ScreenObserverTool._capture_screenshot", return_value="dummy.png"),
            patch(
                "assistant_api.tools.visual_sketch.run_windows_ocr",
                return_value={"words": [{"text": "Export", "x": 420, "y": 140, "w": 52, "h": 22}], "lines": ["Export"]},
            ),
        ):
            ring_res = sketch.run("ring Export button on screen")
            self.assertTrue(ring_res.success)
            self.assertEqual(ring_res.data[0]["annotations"][0]["label"], "Export")
            self.assertEqual(ring_res.data[0]["annotations"][0]["x"], 420)

        # 6. API endpoints: focus, briefing, skills, jobs, region-ask, diagnostics
        client = APIClient()
        f_res = client.post("/api/focus/", {"task": "Coding", "minutes": 30}, format="json")
        self.assertEqual(f_res.status_code, 200)
        self.assertTrue(f_res.json()["active"])
        client.post("/api/focus/", {"action": "stop"}, format="json")

        b_res = client.get("/api/briefing/")
        self.assertEqual(b_res.status_code, 200)
        self.assertIn("summary", b_res.json())

        d_res = client.get("/api/diagnostics/export/")
        self.assertEqual(d_res.status_code, 200)
        self.assertIn("system", d_res.json())

        with patch(
            "assistant_api.tools.screen_observer.ScreenObserverTool.observe_region",
            return_value={"ocr_text": "Quarter 4 Revenue", "vision_analysis": "Shows Q4 revenue chart.", "region": {"x": 10, "y": 10, "w": 120, "h": 80}},
        ):
            r_res = client.post("/api/screen/region-ask/", {"x": 10, "y": 10, "w": 120, "h": 80, "question": "What is this?"}, format="json")
            self.assertEqual(r_res.status_code, 200)
            self.assertIn("Q4 revenue chart", r_res.json()["answer"])

    def test_phantom_hotword_and_ambient_noise_rejection(self) -> None:
        import io
        import wave
        from assistant_api.speech_guard import AlwaysOnSpeechService, is_whisper_hallucination, parse_directed_utterance

        # Bare app/hotword phantoms must NEVER execute — even while the post-reply follow-up window is open
        for phantom in ("Antigravity", "Antigravity.", "Chrome", "Google Chrome", "Spotify", "YouTube"):
            self.assertTrue(is_whisper_hallucination(phantom), phantom)
            self.assertFalse(parse_directed_utterance(phantom, in_followup_window=True).accepted, phantom)
            self.assertFalse(parse_directed_utterance(phantom, in_followup_window=False, allow_direct_commands=True).accepted, phantom)

        # Unknown single words in follow-up window should also be ignored
        self.assertFalse(parse_directed_utterance("Banana", in_followup_window=True).accepted)
        # Real commands and multi-word follow-ups stay accepted
        self.assertTrue(parse_directed_utterance("Open Antigravity", in_followup_window=False, allow_direct_commands=True).accepted)
        self.assertTrue(parse_directed_utterance("summarize that", in_followup_window=True).accepted)

        # Verify stationary room hum / low-confidence 1-word phantom decode is rejected without invoking rescue hotwords
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            t = np.linspace(0, 0.9, 14400, endpoint=False, dtype=np.float32)
            hum = (0.004 * np.sin(2 * np.pi * 60 * t) * 32767).astype(np.int16)
            wf.writeframes(hum.tobytes())

        class LowConfPhantomSeg:
            text = "Antigravity"
            no_speech_prob = 0.52
            avg_logprob = -0.82

        class FakeInfo:
            language = "en"
            duration = 0.9

        class PhantomModel:
            def transcribe(self, *args, **kwargs):
                return [LowConfPhantomSeg()], FakeInfo()

        svc = AlwaysOnSpeechService()
        svc._model = PhantomModel()
        svc._rescue_model = PhantomModel()
        svc.extend_followup(22.0)

        with patch.object(svc.voice_id, "verify_speaker", return_value=(True, 0.9)):
            out = svc.process_passive_audio(
                audio_bytes=buf.getvalue(),
                language_hint="hinglish",
                listen_mode="smart",
                camera_presence="owner",
            )
            self.assertFalse(out["accepted"])
            self.assertEqual(out["command"], "")

    def test_click_pronoun_and_chrome_safety_plus_whatsapp_chat_send(self) -> None:
        from assistant_api.policy import Phase1Policy
        from assistant_api.tools.desktop_input_control import DesktopInputControlTool
        from assistant_api.tools.registry import ToolRegistry

        tool = DesktopInputControlTool()

        # 1. 'click on it' / 'click that' must NEVER search UIA or hit 'AppWindow Custom Title Bar' / Close X
        with (
            patch.object(tool, "_find_uia_element_center") as mk_uia,
            patch.object(tool, "_find_ocr_target_center") as mk_ocr,
            patch.object(tool, "_mouse_click_here") as mk_click,
        ):
            res_it = tool.run("click on it")
            self.assertFalse(res_it.success)
            self.assertIn("exact button", res_it.summary.lower())
            mk_uia.assert_not_called()
            mk_ocr.assert_not_called()
            mk_click.assert_not_called()

        # 2. UIA search rejects window caption/title-bar JSON even if Powershell somehow returned one
        with patch(
            "assistant_api.tools.desktop_input_control.subprocess.run",
            return_value=type("R", (), {"stdout": '{"name":"AppWindow Custom Title Bar","x":1833,"y":20}'})(),
        ):
            self.assertIsNone(tool._find_uia_element_center("Chat"))
            self.assertIsNone(tool._find_uia_element_center("it"))

        # 3. Routing & intent extraction for WhatsApp chat + send message
        reg = ToolRegistry()
        self.assertEqual(reg.choose_tools("open a whatsapp chat and send message"), ["desktop_input_control"])
        self.assertEqual(reg.choose_tools("open the box diaries on WhatsApp"), ["desktop_input_control"])
        self.assertEqual(reg._split_compound_actions("open a whatsapp chat with Rahul and send hello"), [])

        self.assertEqual(tool._extract_whatsapp_intent("open a whatsapp chat and send message"), ("", ""))
        self.assertEqual(tool._extract_whatsapp_intent("open the box diaries on WhatsApp"), ("box diaries", ""))
        self.assertEqual(tool._extract_whatsapp_intent("open a whatsapp chat with Rahul and send hello"), ("Rahul", "hello"))
        self.assertEqual(tool._extract_whatsapp_intent("send message hi there to Rahul on WhatsApp"), ("Rahul", "hi there"))

        # Policy confirms before sending WhatsApp message, and executes search+send safely once confirmed
        pol = Phase1Policy()
        self.assertTrue(pol.evaluate(query="send hi to Rahul on whatsapp", tool_name="desktop_input_control").requires_confirmation)

        with (
            patch("assistant_api.tools.desktop_input_control.find_matching_window", return_value={"hwnd": 4242, "title": "WhatsApp"}),
            patch("assistant_api.tools.desktop_input_control.bring_window_to_front", return_value=(False, True)) as mk_front,
            patch("assistant_api.tools.desktop_input_control.send_hotkey") as mk_key,
            patch("assistant_api.tools.desktop_input_control.send_unicode_text") as mk_type,
            patch.object(tool, "_find_uia_element_center", return_value=None),
        ):
            # Missing contact & text safely focuses WhatsApp + search without clicking Close
            res_ready = tool._handle_whatsapp_action("open a whatsapp chat and send message")
            self.assertTrue(res_ready.success)
            self.assertEqual(res_ready.data[0]["action"], "whatsapp_ready")
            mk_front.assert_called()
            mk_key.assert_called_with("ctrl", "f")

            # Contact + message opens chat via Ctrl+F -> Down -> Enter -> types message -> Enter
            mk_key.reset_mock()
            res_send = tool._handle_whatsapp_action("open a whatsapp chat with Rahul and send hello")
            self.assertTrue(res_send.success)
            self.assertEqual(res_send.data[0]["contact"], "Rahul")
            self.assertEqual(res_send.data[0]["text"], "hello")
            self.assertTrue(res_send.data[0]["message_sent"])
            mk_type.assert_any_call("Rahul")
            mk_type.assert_any_call("hello")

    def test_adaptive_skill_store_persistence_matching_redaction_and_safety(self) -> None:
        from assistant_api.adaptive_screen_agent import AdaptiveSkillStore
        from assistant_api.workspace_features import SkillLibrary

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            skill_lib = SkillLibrary(data_dir=tmp_path)
            with patch("assistant_api.adaptive_screen_agent.get_skill_library", return_value=skill_lib):
                store = AdaptiveSkillStore(data_dir=tmp_path)

                saved = store.save_procedure(
                    app="Slack",
                    trigger="send quick status update",
                    description="Send with api_key=sk-secret99999999 token inside",
                    steps=[
                        {"type": "click_control", "name": "Message Input"},
                        {"type": "type_text", "text": "Deploying now"},
                        {"type": "key", "keys": ["enter"]},
                    ],
                    source="user_taught_text",
                )
                self.assertNotIn("sk-secret", saved.description)
                self.assertIn("[REDACTED]", saved.description)
                self.assertTrue(any("slack send quick status update" in s.get("name", "").lower() for s in skill_lib.list_skills()))

                with self.assertRaises(ValueError):
                    store.save_procedure(
                        app="Terminal",
                        trigger="wipe disk",
                        description="bad",
                        steps=[{"type": "type_text", "text": "rm -rf /"}],
                    )

                reloaded = AdaptiveSkillStore(data_dir=tmp_path)
                matched = reloaded.find_best_match("send quick status update", app_hint="Slack")
                self.assertIsNotNone(matched)
                self.assertEqual(matched.id, saved.id)

                reloaded.record_outcome(saved.id, succeeded=True)
                self.assertEqual(reloaded.list_procedures()[0]["success_count"], 2)
                self.assertTrue(reloaded.delete_procedure(saved.id))
                self.assertEqual(reloaded.list_procedures(), [])

    def test_adaptive_screen_agent_self_discovery_and_teach_fallback(self) -> None:
        from assistant_api.adaptive_screen_agent import AdaptiveScreenAgent, AdaptiveSkillStore
        from assistant_api.workspace_features import SkillLibrary

        fake_snap = {
            "window": {"hwnd": 777, "title": "Slack - Engineering", "app": "Slack", "rect": [0, 0, 1600, 900]},
            "controls": [
                {"name": "New Message", "type": "Button", "x": 140, "y": 180, "w": 120, "h": 34, "rel_x": 0.0875, "rel_y": 0.2},
                {"name": "Send", "type": "Button", "x": 1460, "y": 820, "w": 76, "h": 32, "rel_x": 0.9125, "rel_y": 0.9111},
            ],
            "ocr_words": [
                {"text": "Engineering", "x": 100, "y": 80, "w": 95, "h": 20},
                {"text": "Draft", "x": 310, "y": 820, "w": 55, "h": 18},
            ],
            "ocr_text": "Engineering\nDraft",
        }

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            skill_lib = SkillLibrary(data_dir=tmp_path)
            with patch("assistant_api.adaptive_screen_agent.get_skill_library", return_value=skill_lib):
                store = AdaptiveSkillStore(data_dir=tmp_path)
                agent = AdaptiveScreenAgent(store=store)

                with (
                    patch("assistant_api.adaptive_screen_agent.scan_actionable_screen", return_value=fake_snap),
                    patch("assistant_api.adaptive_screen_agent.get_active_window_context", return_value=fake_snap["window"]),
                    patch("assistant_api.adaptive_screen_agent.ctypes.windll.user32.SetCursorPos") as mk_cursor,
                    patch.object(DesktopInputControlTool, "_mouse_click_here") as mk_click,
                    patch.object(DesktopInputControlTool, "_find_uia_element_center", return_value=(1460, 820, "Send")),
                    patch.object(DesktopInputControlTool, "_find_ocr_target_center", return_value=None),
                    patch("assistant_api.adaptive_screen_agent.bring_window_to_front", return_value=(False, True)),
                    patch("assistant_api.adaptive_screen_agent.find_matching_window", return_value={"hwnd": 777, "title": "Slack - Engineering"}),
                ):
                    # 1) Autonomous planner succeeds and auto-saves procedure as self_discovered
                    llm_plan = json.dumps({
                        "confident": True,
                        "steps": [{"type": "click_control", "name": "Send", "rel_x": 0.9125, "rel_y": 0.9111}],
                        "learn_trigger": "click send icon",
                    })
                    res_auto = agent.try_autonomous_resolve(
                        goal="click the send icon in Slack",
                        llm_generate_fn=lambda _sys, _usr: llm_plan,
                    )
                    self.assertEqual(res_auto["status"], "done")
                    procs = store.list_procedures()
                    self.assertEqual(len(procs), 1)
                    self.assertEqual(procs[0]["source"], "self_discovered")
                    mk_cursor.assert_called()
                    mk_click.assert_called()

                    # 2) Uncertain task generates clickable candidates + numbered teach prompt
                    fresh_dir = tmp_path / "fresh"
                    fresh_dir.mkdir(parents=True, exist_ok=True)
                    agent_fresh = AdaptiveScreenAgent(store=AdaptiveSkillStore(data_dir=fresh_dir))
                    res_uncertain = agent_fresh.try_autonomous_resolve(
                        goal="approve billing invoice",
                        llm_generate_fn=lambda _sys, _usr: json.dumps({"confident": False, "question": "Where should I click?"}),
                    )
                    self.assertEqual(res_uncertain["status"], "teach")
                    teach = res_uncertain["teach_pending"]
                    self.assertEqual(teach["app"], "Slack")
                    self.assertEqual(len(teach["candidates"]), 4)
                    self.assertEqual(teach["annotations"][0]["label"], "#1 New Message")

                    # 3) Verbal teach parses candidate choice and compound explanation
                    choice = agent_fresh.parse_verbal_teach(text="1", pending_teach=teach)
                    self.assertIsNotNone(choice)
                    self.assertEqual(choice[0][0]["name"], "New Message")

                    verbal = agent_fresh.parse_verbal_teach(
                        text="click Draft then type LGTM then press enter",
                        pending_teach=teach,
                    )
                    self.assertIsNotNone(verbal)
                    self.assertEqual([s["type"] for s in verbal[0]], ["click_control", "type_text", "key"])

                    # 4) Screen-click teach stores relative + control target permanently
                    with patch(
                        "assistant_api.adaptive_screen_agent.describe_element_at_point",
                        return_value={
                            "x": 1460,
                            "y": 820,
                            "rel_x": 0.91,
                            "rel_y": 0.91,
                            "control_name": "Send",
                            "control_type": "Button",
                            "app": "Slack",
                            "window_title": "Slack - Engineering",
                        },
                    ):
                        res_click = agent_fresh.apply_teach_click(
                            x=1460,
                            y=820,
                            goal="approve billing invoice",
                            execute_now=True,
                        )
                        self.assertTrue(res_click["ok"])
                        self.assertEqual(res_click["procedure"]["source"], "user_taught_click")

    @override_settings(VORTEX_SECURITY_ENABLED=False, VORTEX_TOOLS_ENABLED=True, VORTEX_SCREEN_OBSERVER_ENABLED=True)
    def test_passive_screen_context_and_teach_reply_in_assistant_service(self) -> None:
        from assistant_api.adaptive_screen_agent import AdaptiveSkillStore
        from assistant_api.services import PromptIntentProfile, ResponseLanguageProfile
        from assistant_api.tools.base import ToolResult
        from assistant_api.workspace_features import SkillLibrary

        svc = AssistantService()
        svc.provider = None

        with (
            patch("assistant_api.adaptive_screen_agent.get_active_window_context", return_value={"app": "Notion", "title": "Roadmap"}),
            patch("assistant_api.adaptive_screen_agent.scan_actionable_screen", return_value={
                "window": {"app": "Notion", "title": "Roadmap"},
                "ocr_text": "Q4 Launch Checklist",
                "controls": [{"name": "Share", "type": "Button"}],
            }) as mk_scan,
        ):
            fast_snap = svc._collect_passive_screen_context("hello", PromptIntentProfile("greeting"), [])
            self.assertEqual(fast_snap["ocr_text"], "")
            mk_scan.assert_not_called()

            screen_snap = svc._collect_passive_screen_context("click share button", PromptIntentProfile("general"), ["desktop_input_control"])
            self.assertEqual(screen_snap["ocr_text"], "Q4 Launch Checklist")
            mk_scan.assert_called_once()

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            skill_lib = SkillLibrary(data_dir=tmp_path)
            with patch("assistant_api.adaptive_screen_agent.get_skill_library", return_value=skill_lib):
                store = AdaptiveSkillStore(data_dir=tmp_path)
                teach_res = ToolResult(
                    name="desktop_input_control",
                    success=True,
                    summary="Need help",
                    data=[{
                        "needs_learning": True,
                        "teach_pending": {
                            "goal": "send message on slack",
                            "app": "Slack",
                            "candidates": [{"index": 1, "label": "Send", "x": 900, "y": 700, "rel_x": 0.9, "rel_y": 0.85}],
                            "annotations": [],
                            "created_at": time.time(),
                        },
                    }],
                )
                captured = svc._capture_pending_teach(user_id="test-u", tool_results=[teach_res])
                self.assertIsNotNone(captured)
                with patch("assistant_api.adaptive_screen_agent.get_learned_skill_store", return_value=store):
                    reply = svc._handle_teach_reply(
                        "1",
                        "1",
                        user_id="test-u",
                        language_profile=ResponseLanguageProfile("english", False),
                    )
                    self.assertIsNotNone(reply)
                    # "send message on slack" must still pause at Phase1Policy confirmation before clicking Send!
                    self.assertEqual(reply.source, "policy_confirmation")
                    self.assertIsNotNone(reply.confirmation_pending)
                    self.assertEqual(len(store.list_procedures()), 1)

            # Cancel clears pending teach cleanly
            svc._capture_pending_teach(
                user_id="test-u",
                tool_results=[ToolResult(
                    name="desktop_input_control",
                    success=True,
                    summary="Need help",
                    data=[{"needs_learning": True, "teach_pending": {"goal": "click x", "created_at": time.time()}}],
                )],
            )
            cancel_reply = svc._handle_teach_reply(
                "skip",
                "skip",
                user_id="test-u",
                language_profile=ResponseLanguageProfile("english", False),
            )
            self.assertEqual(cancel_reply.source, "teach_cancelled")

    @override_settings(VORTEX_SECURITY_ENABLED=False, VORTEX_TOOLS_ENABLED=True)
    def test_teach_click_and_learned_procedures_api_endpoints(self) -> None:
        from assistant_api.adaptive_screen_agent import AdaptiveSkillStore
        from assistant_api.models import Conversation
        from assistant_api.workspace_features import SkillLibrary

        client = APIClient()
        health = client.get("/api/health/")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.data["api_version"], 13)

        conv = Conversation.objects.create(title="Teach Session", user_id="local-user")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            skill_lib = SkillLibrary(data_dir=tmp_path)
            with patch("assistant_api.adaptive_screen_agent.get_skill_library", return_value=skill_lib):
                store = AdaptiveSkillStore(data_dir=tmp_path)
                with (
                    patch("assistant_api.adaptive_screen_agent.get_learned_skill_store", return_value=store),
                    patch("assistant_api.adaptive_screen_agent.get_active_window_context", return_value={"app": "Notion", "title": "Notion - Notes", "rect": [0, 0, 1280, 840]}),
                    patch(
                        "assistant_api.adaptive_screen_agent.describe_element_at_point",
                        return_value={
                            "x": 512,
                            "y": 420,
                            "rel_x": 0.4,
                            "rel_y": 0.5,
                            "control_name": "Save Draft",
                            "control_type": "Button",
                            "app": "Notion",
                            "window_title": "Notion - Notes",
                        },
                    ),
                    patch("assistant_api.adaptive_screen_agent.ctypes.windll.user32.SetCursorPos"),
                    patch.object(DesktopInputControlTool, "_mouse_click_here") as mk_click,
                    patch.object(DesktopInputControlTool, "_find_uia_element_center", return_value=(512, 420, "Save Draft")),
                    patch.object(DesktopInputControlTool, "_find_ocr_target_center", return_value=None),
                    patch("assistant_api.adaptive_screen_agent.bring_window_to_front", return_value=(False, True)),
                    patch("assistant_api.adaptive_screen_agent.find_matching_window", return_value={"hwnd": 88, "title": "Notion - Notes"}),
                ):
                    res = client.post(
                        "/api/screen/teach-click/",
                        data={"x": 512, "y": 420, "goal": "save draft note", "conversation_id": conv.id, "execute_now": True},
                        format="json",
                    )
                    self.assertEqual(res.status_code, 200)
                    self.assertTrue(res.data["ok"])
                    self.assertEqual(res.data["procedure"]["app"], "notion")
                    self.assertIsNotNone(res.data["assistant_message"])
                    mk_click.assert_called()

                    # Policy gate prevents auto-click when taught goal implies sending
                    mk_click.reset_mock()
                    res_send = client.post(
                        "/api/screen/teach-click/",
                        data={"x": 920, "y": 780, "goal": "send message on slack", "execute_now": True},
                        format="json",
                    )
                    self.assertEqual(res_send.status_code, 200)
                    self.assertFalse(res_send.data["executed"])
                    mk_click.assert_not_called()

                    listed = client.get("/api/procedures/")
                    self.assertEqual(listed.status_code, 200)
                    self.assertEqual(len(listed.data["procedures"]), 2)

                    proc_id = listed.data["procedures"][0]["id"]
                    deleted = client.delete(f"/api/procedures/?id={proc_id}")
                    self.assertEqual(deleted.status_code, 200)
                    self.assertTrue(deleted.data["ok"])

                    deleted_again = client.delete(f"/api/procedures/?id={proc_id}")
                    self.assertEqual(deleted_again.status_code, 404)

    def test_in_app_open_first_chat_routing_and_grouped_ocr_rows(self) -> None:
        from assistant_api.adaptive_screen_agent import (
            AdaptiveScreenAgent,
            AdaptiveSkillStore,
            _collect_list_row_candidates,
            _group_ocr_lines,
        )
        from assistant_api.workspace_features import SkillLibrary

        reg = ToolRegistry()
        self.assertEqual(reg.choose_tools("Open the first chat"), ["desktop_input_control"])
        self.assertEqual(reg.choose_tools("open the second message"), ["desktop_input_control"])
        self.assertEqual(reg.choose_tools("open unread chat"), ["desktop_input_control"])
        self.assertEqual(reg.choose_tools("open Chrome"), ["desktop_app_control"])
        self.assertEqual(reg.choose_tools("open settings"), ["desktop_app_control"])

        wa_snap = {
            "window": {"hwnd": 555, "title": "WhatsApp", "app": "whatsapp", "rect": [0, 0, 1920, 1080]},
            "controls": [],
            "ocr_words": [
                {"text": "Chats", "x": 85, "y": 90, "w": 55, "h": 22},
                {"text": "All", "x": 92, "y": 205, "w": 24, "h": 18},
                {"text": "Unread", "x": 140, "y": 205, "w": 48, "h": 18},
                {"text": "The", "x": 120, "y": 270, "w": 28, "h": 18},
                {"text": "Hostel", "x": 152, "y": 270, "w": 48, "h": 18},
                {"text": "Co", "x": 205, "y": 270, "w": 22, "h": 18},
                {"text": "30s", "x": 120, "y": 298, "w": 28, "h": 14},
                {"text": "now", "x": 152, "y": 298, "w": 30, "h": 14},
                {"text": "Snapmint", "x": 120, "y": 445, "w": 72, "h": 18},
                {"text": "AVOID", "x": 120, "y": 472, "w": 46, "h": 14},
            ],
            "ocr_text": "Chats\nThe Hostel Co\nSnapmint",
        }
        grouped = _group_ocr_lines(wa_snap["ocr_words"], win_rect=wa_snap["window"]["rect"])
        self.assertTrue(any(ln["text"] == "The Hostel Co" for ln in grouped))

        rows = _collect_list_row_candidates(wa_snap, pane="left_list")
        self.assertEqual([r["label"] for r in rows], ["The Hostel Co", "Snapmint"])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            skill_lib = SkillLibrary(data_dir=tmp_path)
            with patch("assistant_api.adaptive_screen_agent.get_skill_library", return_value=skill_lib):
                store = AdaptiveSkillStore(data_dir=tmp_path)
                agent = AdaptiveScreenAgent(store=store)
                with (
                    patch("assistant_api.adaptive_screen_agent.scan_actionable_screen", return_value=wa_snap),
                    patch("assistant_api.adaptive_screen_agent.get_active_window_context", return_value=wa_snap["window"]),
                    patch("assistant_api.adaptive_screen_agent.ctypes.windll.user32.SetCursorPos") as mk_cursor,
                    patch.object(DesktopInputControlTool, "_mouse_click_here") as mk_click,
                    patch.object(DesktopInputControlTool, "_find_uia_element_center", return_value=None),
                    patch.object(DesktopInputControlTool, "_find_ocr_target_center", return_value=None),
                    patch("assistant_api.adaptive_screen_agent.bring_window_to_front", return_value=(False, True)),
                    patch("assistant_api.adaptive_screen_agent.find_matching_window", return_value={"hwnd": 555, "title": "WhatsApp"}),
                ):
                    res = agent.try_autonomous_resolve(goal="Open the first chat", llm_generate_fn=None)
                    self.assertEqual(res["status"], "done")
                    self.assertIn("The Hostel Co", res["summary"])
                    mk_cursor.assert_called_with(rows[0]["x"], rows[0]["y"])
                    mk_click.assert_called()

                # Unknown dynamic app name falls back from desktop_app_control to screen target when WhatsApp is open
                with (
                    patch("assistant_api.adaptive_screen_agent.get_learned_skill_store", return_value=AdaptiveSkillStore(data_dir=tmp_path / "fb")),
                    patch("assistant_api.adaptive_screen_agent.scan_actionable_screen", return_value=wa_snap),
                    patch("assistant_api.adaptive_screen_agent.get_active_window_context", return_value=wa_snap["window"]),
                    patch("assistant_api.tools.desktop_app_control.find_matching_window", return_value=None),
                    patch("assistant_api.tools.desktop_app_control._get_start_menu_shortcuts", return_value=[]),
                    patch("assistant_api.adaptive_screen_agent.ctypes.windll.user32.SetCursorPos"),
                    patch.object(DesktopInputControlTool, "_mouse_click_here") as mk_click2,
                    patch.object(DesktopInputControlTool, "_find_uia_element_center", return_value=None),
                    patch.object(DesktopInputControlTool, "_find_ocr_target_center", side_effect=lambda txt: (156, 454, txt) if "snapmint" in txt.lower() else None),
                    patch("assistant_api.adaptive_screen_agent.bring_window_to_front", return_value=(False, True)),
                    patch("assistant_api.adaptive_screen_agent.find_matching_window", return_value={"hwnd": 555, "title": "WhatsApp"}),
                ):
                    res_fb = reg._run_tool_guarded("desktop_app_control", "open Snapmint")
                    self.assertTrue(res_fb.success)
                    self.assertIn("Snapmint", res_fb.summary)
                    mk_click2.assert_called()

    @override_settings(VORTEX_SECURITY_ENABLED=False, VORTEX_TOOLS_ENABLED=True, VORTEX_SCREEN_OBSERVER_ENABLED=True)
    def test_spoken_filler_prefix_open_whatsapp_routes_fast_without_ocr_or_llm(self) -> None:
        reg = ToolRegistry()
        for phrase in (
            "listen please open WhatsApp",
            "hey vortex please open Chrome",
            "can you please open Spotify?",
            "suno open Antigravity",
            "bro close Notepad",
        ):
            self.assertEqual(reg.choose_tools(phrase), ["desktop_app_control"], msg=phrase)

        svc = AssistantService()

        class _ExplodingProvider:
            name = "ollama"

            def generate(self, *_args, **_kwargs):
                raise AssertionError("LLM planner/generation must not run for direct open WhatsApp commands")

            def generate_stream(self, *_args, **_kwargs):
                raise AssertionError("LLM streaming must not run for direct open WhatsApp commands")

        svc.provider = _ExplodingProvider()
        with (
            patch("assistant_api.adaptive_screen_agent.scan_actionable_screen", side_effect=AssertionError("Screen OCR must be skipped for fast open WhatsApp")),
            patch("assistant_api.tools.desktop_app_control.find_matching_window", return_value=None),
            patch("assistant_api.tools.desktop_app_control.subprocess.Popen") as mk_popen,
        ):
            reply = svc.build_reply(
                user_text="listen please open WhatsApp",
                history=(),
                user_id="local-user",
                conversation_id=None,
            )
            self.assertEqual(reply.source, "tool_direct")
            self.assertIn("whatsapp", reply.content.lower())
            mk_popen.assert_called_once()

            # Pronoun follow-up with spoken filler also skips LLM & launches fast
            mk_popen.reset_mock()
            with patch("assistant_api.tools.desktop_app_control.find_matching_window", return_value={"hwnd": 999, "title": "WhatsApp"}):
                with patch("assistant_api.tools.desktop_app_control.bring_window_to_front", return_value=(True, True)) as mk_front:
                    reply_pronoun = svc.build_reply(
                        user_text="listen please open it",
                        history=[{"role": "user", "content": "open WhatsApp"}],
                        user_id="local-user",
                        conversation_id=None,
                    )
                    self.assertEqual(reply_pronoun.source, "tool_direct")
                    self.assertIn("whatsapp", reply_pronoun.content.lower())
                    mk_front.assert_called_once()
                    mk_popen.assert_not_called()

    @override_settings(VORTEX_SECURITY_ENABLED=False, VORTEX_TOOLS_ENABLED=True)
    def test_circle_to_ask_region_send_message_click_and_copy(self) -> None:
        from assistant_api.adaptive_screen_agent import _parse_circled_send_text, is_circled_region_action_query

        self.assertEqual(_parse_circled_send_text("send him a hy"), (True, "hy"))
        self.assertEqual(_parse_circled_send_text("send her hello"), (True, "hello"))
        self.assertEqual(_parse_circled_send_text("reply ok got it"), (True, "ok got it"))
        self.assertEqual(_parse_circled_send_text("send a message see you soon"), (True, "see you soon"))
        self.assertEqual(_parse_circled_send_text("send him a message"), (True, ""))
        self.assertTrue(is_circled_region_action_query("send him a hy"))
        self.assertTrue(is_circled_region_action_query("open this chat"))
        self.assertFalse(is_circled_region_action_query("what does this error mean?"))

        svc = AssistantService()
        svc.provider = None
        client = APIClient()
        fake_region = {
            "region": {"x": 160, "y": 420, "w": 220, "h": 64},
            "screenshot_path": "",
            "ocr_text": "Timmo Bua\nCv kaise banae",
            "ocr_lines": ["Timmo Bua", "Cv kaise banae"],
            "vision_analysis": "",
        }
        wa_win = {"hwnd": 555, "title": "WhatsApp", "app": "whatsapp", "rect": [0, 0, 1920, 1080], "is_minimized": False}

        with (
            patch("assistant_api.views.get_assistant_service", return_value=svc),
            patch("assistant_api.tools.screen_observer.ScreenObserverTool.observe_region", return_value=fake_region) as mk_obs,
            patch("assistant_api.adaptive_screen_agent.get_active_window_context", return_value=wa_win),
            patch("assistant_api.adaptive_screen_agent.bring_window_to_front", return_value=(False, False)) as mk_front,
            patch("assistant_api.adaptive_screen_agent.ctypes.windll.user32.SetCursorPos") as mk_cursor,
            patch.object(DesktopInputControlTool, "_mouse_click_here") as mk_click,
            patch.object(DesktopInputControlTool, "_find_uia_element_center", return_value=None),
            patch("assistant_api.tools.desktop_input_control.send_unicode_text") as mk_type,
            patch("assistant_api.tools.desktop_input_control.send_hotkey") as mk_key,
            patch("assistant_api.tools.desktop_input_control.set_clipboard_text", return_value=True) as mk_clip,
        ):
            # 1) "send him a hy" over a circled WhatsApp chat skips slow Vision & gates via confirmation
            res = client.post(
                "/api/screen/region-ask/",
                data={"x": 160, "y": 420, "w": 220, "h": 64, "question": "send him a hy"},
                format="json",
            )
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.data["executed"])
            self.assertEqual(res.data["confirmation_pending"]["tool_name"], "circle_to_ask_action")
            self.assertIn("Timmo Bua", res.data["answer"])
            self.assertIn("hy", res.data["answer"])
            mk_obs.assert_called_with(x=160, y=420, w=220, h=64, query="send him a hy", include_vision=False)
            mk_click.assert_not_called()
            mk_type.assert_not_called()

            # 2) Confirming clicks the circled chat center (270, 452), types "hy", and sends Enter
            conf_res = client.post(
                "/api/chat/",
                data={"message": "confirm", "memory_enabled": False},
                format="json",
            )
            self.assertIn(conf_res.status_code, (200, 201))
            self.assertEqual(conf_res.data["source"], "tool_confirmed")
            self.assertIn("hy", conf_res.data["assistant_message"]["content"])
            mk_front.assert_called_with(555, maximize=False)
            mk_cursor.assert_any_call(270, 452)
            mk_click.assert_called_with("left")
            mk_type.assert_called_with("hy")
            mk_key.assert_called_with("enter")

            # 3) "open this" executes immediate click on circled center
            mk_click.reset_mock()
            res_open = client.post(
                "/api/screen/region-ask/",
                data={"x": 160, "y": 420, "w": 220, "h": 64, "question": "open this"},
                format="json",
            )
            self.assertEqual(res_open.status_code, 200)
            self.assertTrue(res_open.data["executed"])
            mk_click.assert_called_with("left")

            # 4) "copy text" puts circled OCR text into clipboard cleanly
            res_copy = client.post(
                "/api/screen/region-ask/",
                data={"x": 160, "y": 420, "w": 220, "h": 64, "question": "copy text"},
                format="json",
            )
            self.assertEqual(res_copy.status_code, 200)
            self.assertTrue(res_copy.data["executed"])
            mk_clip.assert_called_with("Timmo Bua\nCv kaise banae")

    @override_settings(VORTEX_SECURITY_ENABLED=False, VORTEX_TOOLS_ENABLED=True)
    def test_send_emoji_and_open_chat_message_on_whatsapp(self) -> None:
        from assistant_api.policy import Phase1Policy
        from assistant_api.tools.desktop_input_control import send_unicode_text

        reg = ToolRegistry()
        self.assertEqual(reg.choose_tools("Send him a funny emoji"), ["desktop_input_control"])
        self.assertEqual(reg.choose_tools("send hi to Papa on WhatsApp"), ["desktop_input_control"])

        pol = Phase1Policy()
        self.assertTrue(pol.evaluate(query="Send him a funny emoji", tool_name="desktop_input_control").requires_confirmation)

        self.assertEqual(DesktopInputControlTool.resolve_send_payload("a funny emoji"), "😂")
        self.assertEqual(DesktopInputControlTool.resolve_send_payload("a heart emoji"), "❤️")
        self.assertEqual(DesktopInputControlTool.resolve_send_payload("hy"), "hy")

        # Non-BMP Unicode emoji ("😂") must paste via CF_UNICODETEXT clipboard instead of truncating 16-bit ScanCode
        with (
            patch("assistant_api.tools.desktop_input_control.set_clipboard_text", return_value=True) as mk_clip,
            patch("assistant_api.tools.desktop_input_control.send_hotkey") as mk_key,
        ):
            send_unicode_text("😂")
            mk_clip.assert_called_once_with("😂")
            mk_key.assert_called_once_with("ctrl", "v")

        # End-to-end: "Send him a funny emoji" asks confirmation (never unimplemented guardrail), then sends 😂 in open WhatsApp chat
        svc = AssistantService()
        svc.provider = None
        client = APIClient()
        wa_win = {"hwnd": 555, "title": "WhatsApp", "app": "whatsapp", "rect": [0, 0, 1920, 1032], "is_minimized": False}

        with (
            patch("assistant_api.views.get_assistant_service", return_value=svc),
            patch("assistant_api.adaptive_screen_agent.get_active_window_context", return_value=wa_win),
            patch("assistant_api.tools.desktop_input_control.bring_window_to_front", return_value=(False, False)) as mk_front,
            patch("assistant_api.tools.desktop_input_control.ctypes.windll.user32.SetCursorPos") as mk_cursor,
            patch.object(DesktopInputControlTool, "_mouse_click_here") as mk_click,
            patch.object(DesktopInputControlTool, "_find_uia_element_center", return_value=(1100, 984, "Type a message")),
            patch("assistant_api.tools.desktop_input_control.send_unicode_text") as mk_type,
            patch("assistant_api.tools.desktop_input_control.send_hotkey") as mk_send_key,
        ):
            res = client.post(
                "/api/chat/",
                data={"message": "Send him a funny emoji", "memory_enabled": False},
                format="json",
            )
            self.assertIn(res.status_code, (200, 201))
            self.assertEqual(res.data["source"], "policy_confirmation")
            self.assertIsNotNone(res.data["confirmation_pending"])
            mk_type.assert_not_called()

            conf = client.post(
                "/api/chat/",
                data={"message": "confirm", "memory_enabled": False},
                format="json",
            )
            self.assertIn(conf.status_code, (200, 201))
            self.assertEqual(conf.data["source"], "tool_confirmed")
            self.assertIn("😂", conf.data["assistant_message"]["content"])
            mk_front.assert_called_with(555, maximize=False)
            mk_cursor.assert_called_with(1100, 984)
            mk_click.assert_called_with("left")
            mk_type.assert_called_with("😂")
            mk_send_key.assert_called_with("enter")










