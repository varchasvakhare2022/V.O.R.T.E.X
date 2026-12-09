from __future__ import annotations

from pathlib import Path
import tempfile
from unittest.mock import patch

import cv2
import numpy as np
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from assistant_api.security import SecurityGuardianService
from assistant_api.speech import SpeechTranscriptionService
from assistant_api.speech_guard import (
    AlwaysOnSpeechService,
    VoiceIdentityService,
    analyze_speech_energy,
    decode_audio_to_16k_mono,
    parse_directed_utterance,
)
from assistant_api.tools.code_repo_reader import CodeRepoReaderTool
from assistant_api.tools.document_reader import DocumentReaderTool
from assistant_api.tools.registry import ToolRegistry
from assistant_api.tools.system_health import SystemHealthTool
from assistant_api.tools.wikipedia import WikipediaTool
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



