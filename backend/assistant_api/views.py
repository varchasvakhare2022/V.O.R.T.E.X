from __future__ import annotations

import threading
import time

from django.conf import settings
from django.db import close_old_connections
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Conversation, Message
from .security import get_security_guardian
from .speech import SpeechTranscriptionService
from .speech_guard import decode_audio_to_16k_mono, get_always_on_speech_service
from .tools.system_health import SystemHealthTool
from .serializers import (
    ChatRequestSerializer,
    ConversationCreateSerializer,
    ConversationSerializer,
    EnrollBeginSerializer,
    EnrollCompleteSerializer,
    EnrollSampleSerializer,
    MemorySearchSerializer,
    MessageSerializer,
    PinSetSerializer,
    PinUnlockSerializer,
    SecuritySettingsSerializer,
)
from .services import AssistantService


_assistant_service: AssistantService | None = None
_speech_service: SpeechTranscriptionService | None = None
_service_lock = threading.Lock()


def get_assistant_service() -> AssistantService:
    global _assistant_service
    if _assistant_service is None:
        with _service_lock:
            if _assistant_service is None:
                _assistant_service = AssistantService()
    return _assistant_service


def get_speech_transcription_service() -> SpeechTranscriptionService:
    global _speech_service
    if _speech_service is None:
        with _service_lock:
            if _speech_service is None:
                _speech_service = SpeechTranscriptionService()
    return _speech_service


def _schedule_message_embeddings(pairs: list[tuple[int, str]], assistant_service: AssistantService) -> None:
    """Compute and backfill message embeddings in the background so chat/actions never wait on SentenceTransformer."""
    if not pairs or "test" in str(settings.DATABASES.get("default", {}).get("NAME", "")).lower():
        return

    def _worker() -> None:
        try:
            close_old_connections()
            for msg_id, text in pairs:
                vec = assistant_service.build_embedding(text)
                if vec:
                    Message.objects.filter(pk=msg_id).update(embedding=vec)
        except Exception:
            pass
        finally:
            close_old_connections()

    threading.Thread(target=_worker, name="vortex-embed-backfill", daemon=True).start()
def _locked_response() -> Response | None:
    if not getattr(settings, "VORTEX_SECURITY_ENABLED", True):
        return None
    guardian = get_security_guardian()
    if guardian.state == "LOCKED":
        return Response(
            {
                "detail": "VORTEX is locked. Verify your face or backup PIN to continue.",
                "locked": True,
                "lock_reason": guardian.lock_reason,
            },
            status=status.HTTP_423_LOCKED,
        )
    return None


class HealthView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        provider = settings.VORTEX_LLM_PROVIDER or "fallback"
        if _assistant_service is not None and _assistant_service.provider is not None:
            provider = _assistant_service.provider.name
        return Response(
            {
                "status": "ok",
                "api_version": 3,
                "provider": provider,
                "database": getattr(settings, "ACTIVE_DB_BACKEND", "sqlite"),
                "database_fallback_reason": getattr(settings, "DB_FALLBACK_REASON", ""),
            }
        )


class ConversationListCreateView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        conversations = Conversation.objects.all()
        serializer = ConversationSerializer(conversations, many=True)
        return Response(serializer.data)

    def post(self, request):
        serializer = ConversationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        conversation = Conversation.objects.create(
            user_id=serializer.validated_data.get("user_id", "local-user"),
            title=serializer.validated_data.get("title") or "New conversation",
            mode=serializer.validated_data.get("mode") or "general",
            memory_enabled=serializer.validated_data.get("memory_enabled", True),
        )
        return Response(ConversationSerializer(conversation).data, status=status.HTTP_201_CREATED)


class ConversationMessagesView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request, conversation_id: int):
        conversation = get_object_or_404(Conversation, pk=conversation_id)
        serializer = MessageSerializer(conversation.messages.all(), many=True)
        return Response(serializer.data)


class ConversationDetailView(APIView):
    authentication_classes = []
    permission_classes = []

    def delete(self, request, conversation_id: int):
        locked = _locked_response()
        if locked is not None:
            return locked
        conversation = get_object_or_404(Conversation, pk=conversation_id)
        conversation.delete()
        return Response({"ok": True, "deleted_id": conversation_id})


class MemoryNotesView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        notes = get_assistant_service().memory.list_recent(limit=30)
        return Response(
            {
                "notes": [
                    {
                        "id": item.id,
                        "timestamp": item.timestamp,
                        "category": item.category,
                        "text": item.text,
                    }
                    for item in reversed(notes)
                ]
            }
        )

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        text = str(request.data.get("text") or "").strip()
        category = str(request.data.get("category") or "note").strip() or "note"
        if not text:
            return Response({"detail": "note text is required"}, status=status.HTTP_400_BAD_REQUEST)
        item = get_assistant_service().memory.add(text, category=category)
        return Response(
            {
                "id": item.id,
                "timestamp": item.timestamp,
                "category": item.category,
                "text": item.text,
            },
            status=status.HTTP_201_CREATED,
        )

    def delete(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        note_id = request.query_params.get("id") or request.data.get("id")
        if not note_id:
            return Response({"detail": "note id is required"}, status=status.HTTP_400_BAD_REQUEST)
        deleted = get_assistant_service().memory.delete_by_id(int(note_id))
        return Response({"ok": deleted})


class SystemTelemetryView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        result = SystemHealthTool().run("system health")
        return Response(result.data[0] if result.data else {})


class ChatView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked

        serializer = ChatRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        conversation_id = serializer.validated_data.get("conversation_id")
        user_text = serializer.validated_data["message"].strip()
        user_id = serializer.validated_data.get("user_id", "local-user")
        requested_session_id = serializer.validated_data.get("session_id", "")
        mode = serializer.validated_data.get("mode", "general")
        memory_enabled = serializer.validated_data.get("memory_enabled", True)
        memory_scope = serializer.validated_data.get("memory_scope", "session")

        if conversation_id:
            conversation = get_object_or_404(Conversation, pk=conversation_id)
        else:
            conversation = Conversation.objects.create(
                user_id=user_id,
                title="New conversation",
                mode=mode,
                memory_enabled=memory_enabled,
            )

        if conversation.user_id != user_id:
            return Response({"detail": "conversation does not belong to this user"}, status=status.HTTP_404_NOT_FOUND)

        conversation.mode = mode or conversation.mode
        conversation.memory_enabled = memory_enabled
        conversation.save(update_fields=["mode", "memory_enabled", "updated_at"])

        if conversation.title == "New conversation":
            conversation.title = user_text[:48] + ("..." if len(user_text) > 48 else "")
            conversation.save(update_fields=["title", "updated_at"])

        assistant_service = get_assistant_service()
        user_message = Message.objects.create(
            conversation=conversation,
            user_id=user_id,
            session_id=requested_session_id or str(conversation.id),
            role=Message.ROLE_USER,
            content=user_text,
            embedding=None,
            metadata={
                "mode": mode,
                "memory_enabled": memory_enabled,
                "memory_scope": memory_scope,
            },
        )

        history = [
            {"role": item.role, "content": item.content}
            for item in conversation.messages.exclude(pk=user_message.pk).order_by("created_at", "id")
        ]
        reply = assistant_service.build_reply(
            user_text=user_text,
            history=history,
            user_id=user_id,
            conversation_id=conversation.id,
            mode=mode,
            memory_enabled=memory_enabled,
            memory_scope=memory_scope,
            exclude_message_ids=[user_message.pk],
        )

        assistant_message = Message.objects.create(
            conversation=conversation,
            user_id=user_id,
            session_id=requested_session_id or str(conversation.id),
            role=Message.ROLE_ASSISTANT,
            content=reply.content,
            embedding=None,
            metadata={
                "mode": mode,
                "memory_enabled": memory_enabled,
                "memory_scope": memory_scope,
                "reply_source": reply.source,
                "retrieved_message_ids": [item.message_id for item in reply.retrieved_memories],
                "tools_used": [tool.name for tool in reply.tool_results if tool.success],
            },
        )

        if memory_enabled:
            _schedule_message_embeddings(
                [(user_message.pk, user_text), (assistant_message.pk, reply.content)],
                assistant_service,
            )

        response_data = {
            "conversation": ConversationSerializer(conversation).data,
            "user_message": MessageSerializer(user_message).data,
            "assistant_message": MessageSerializer(assistant_message).data,
            "source": reply.source,
            "memory_enabled": memory_enabled,
            "memory_scope": memory_scope,
            "retrieved_memories": [
                {
                    "message_id": item.message_id,
                    "conversation_id": item.conversation_id,
                    "role": item.role,
                    "content": item.content,
                    "score": round(item.score, 4),
                    "created_at": item.created_at,
                }
                for item in reply.retrieved_memories
            ],
            "tool_results": [tool.to_dict() for tool in reply.tool_results],
        }
        return Response(response_data, status=status.HTTP_201_CREATED)


class MemorySearchView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked

        serializer = MemorySearchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        results = get_assistant_service().search_memories(
            query=serializer.validated_data["query"],
            user_id=serializer.validated_data.get("user_id", "local-user"),
            conversation_id=serializer.validated_data.get("conversation_id"),
            memory_scope=serializer.validated_data.get("memory_scope", "global"),
            top_k=serializer.validated_data.get("top_k", 5),
        )

        return Response(
            {
                "results": [
                    {
                        "message_id": item.message_id,
                        "conversation_id": item.conversation_id,
                        "role": item.role,
                        "content": item.content,
                        "score": round(item.score, 4),
                        "created_at": item.created_at,
                    }
                    for item in results
                ]
            }
        )


class SpeechTranscriptionView(APIView):
    authentication_classes = []
    permission_classes = []
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked

        audio_file = request.FILES.get("audio")
        if not audio_file:
            return Response({"detail": "audio file is required"}, status=status.HTTP_400_BAD_REQUEST)

        language_hint = request.data.get("language", "hinglish")

        try:
            result = get_speech_transcription_service().transcribe(audio_file, language_hint=language_hint)
        except RuntimeError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except Exception as exc:
            return Response({"detail": f"speech transcription failed: {exc}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response(
            {
                "text": result.text,
                "language": result.language,
                "duration": result.duration,
            }
        )


class AlwaysOnListenView(APIView):
    authentication_classes = []
    permission_classes = []
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked

        audio_file = request.FILES.get("audio")
        if not audio_file:
            return Response({"detail": "audio file is required"}, status=status.HTTP_400_BAD_REQUEST)

        language_hint = str(request.data.get("language", "hinglish"))
        require_wake_word = str(request.data.get("require_wake_word", "true")).lower() != "false"
        listen_mode = request.data.get("listen_mode")
        audio_bytes = audio_file.read()

        guardian = get_security_guardian()
        camera_presence = guardian.presence_status if getattr(settings, "VORTEX_SECURITY_ENABLED", True) else "owner"

        try:
            result = get_always_on_speech_service().process_passive_audio(
                audio_bytes=audio_bytes,
                language_hint=language_hint,
                require_wake_word=require_wake_word,
                listen_mode=str(listen_mode) if listen_mode is not None else None,
                camera_presence=camera_presence,
            )
            return Response(result)
        except Exception as exc:
            return Response({"detail": f"always-on listen failed: {exc}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class VoiceProfileStatusView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        return Response(get_always_on_speech_service().voice_id.get_status())


class VoiceEnrollSampleView(APIView):
    authentication_classes = []
    permission_classes = []
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked

        audio_file = request.FILES.get("audio")
        if not audio_file:
            return Response({"detail": "audio file is required"}, status=status.HTTP_400_BAD_REQUEST)

        reset = str(request.data.get("reset", "false")).lower() == "true"
        audio_16k, _ = decode_audio_to_16k_mono(audio_file.read())
        ok, message, state = get_always_on_speech_service().voice_id.enroll_sample(audio_16k, reset=reset)
        code = status.HTTP_200_OK if ok else status.HTTP_400_BAD_REQUEST
        return Response({"ok": ok, "detail": message, "voice": state}, status=code)


class VoiceEnrollCompleteView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        mode = str(request.data.get("mode", "replace"))
        ok, message, state = get_always_on_speech_service().voice_id.complete_enrollment(mode=mode)
        code = status.HTTP_200_OK if ok else status.HTTP_400_BAD_REQUEST
        return Response({"ok": ok, "detail": message, "voice": state}, status=code)


class VoiceResetView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        state = get_always_on_speech_service().voice_id.reset_profile()
        return Response({"ok": True, "detail": "Voice profile cleared.", "voice": state})


class VoiceGuardSettingsView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        guard_enabled = request.data.get("guard_enabled")
        threshold = request.data.get("threshold")
        state = get_always_on_speech_service().voice_id.update_settings(
            guard_enabled=bool(guard_enabled) if guard_enabled is not None else None,
            threshold=float(threshold) if threshold is not None else None,
        )
        return Response({"ok": True, "voice": state})


class SecurityStatusView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        return Response(get_security_guardian().get_status())


class SecurityFrameView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        overlay = request.query_params.get("overlay", "1") != "0"
        last_seq = request.query_params.get("last_seq")
        jpeg, seq = get_security_guardian().get_latest_jpeg_with_seq(overlay=overlay)
        if not jpeg:
            return Response(status=status.HTTP_204_NO_CONTENT)
        if last_seq is not None and str(seq) == str(last_seq):
            return Response(status=status.HTTP_204_NO_CONTENT)
        response = HttpResponse(jpeg, content_type="image/jpeg")
        response["Cache-Control"] = "no-store, no-cache, must-revalidate"
        return response


class SecurityStreamView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        overlay = request.query_params.get("overlay", "1") != "0"
        guardian = get_security_guardian()

        def frame_generator():
            while True:
                jpeg = guardian.get_latest_jpeg(overlay=overlay)
                if jpeg:
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        b"Content-Length: " + str(len(jpeg)).encode("ascii") + b"\r\n\r\n"
                        + jpeg
                        + b"\r\n"
                    )
                time.sleep(0.14)

        response = StreamingHttpResponse(
            frame_generator(),
            content_type="multipart/x-mixed-replace; boundary=frame",
        )
        response["Cache-Control"] = "no-store"
        return response


class SecurityLockView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        reason = str(request.data.get("reason") or "manual_lock")[:64]
        return Response(get_security_guardian().lock_now(reason=reason))


class SecurityUnlockPinView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = PinUnlockSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ok, message, state = get_security_guardian().verify_and_unlock_pin(serializer.validated_data["pin"])
        code = status.HTTP_200_OK if ok else status.HTTP_403_FORBIDDEN
        return Response({"ok": ok, "detail": message, "security": state}, status=code)


class SecuritySetupBypassView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        ok, message, state = get_security_guardian().initial_setup_unlock()
        code = status.HTTP_200_OK if ok else status.HTTP_403_FORBIDDEN
        return Response({"ok": ok, "detail": message, "security": state}, status=code)


class SecuritySetPinView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = PinSetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        guardian = get_security_guardian()
        ok, message = guardian.set_pin(
            new_pin=serializer.validated_data["new_pin"],
            current_pin=serializer.validated_data.get("current_pin", ""),
        )
        code = status.HTTP_200_OK if ok else status.HTTP_403_FORBIDDEN
        return Response({"ok": ok, "detail": message, "security": guardian.get_status()}, status=code)


class SecurityEnrollBeginView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = EnrollBeginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ok, message, state = get_security_guardian().begin_enrollment(
            reset_staging=serializer.validated_data.get("reset_staging", True)
        )
        code = status.HTTP_200_OK if ok else status.HTTP_403_FORBIDDEN
        return Response({"ok": ok, "detail": message, "security": state}, status=code)


class SecurityEnrollSampleView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = EnrollSampleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ok, message, state = get_security_guardian().capture_enrollment_sample(
            label=serializer.validated_data.get("label", "front")
        )
        code = status.HTTP_200_OK if ok else status.HTTP_400_BAD_REQUEST
        return Response({"ok": ok, "detail": message, "security": state}, status=code)


class SecurityEnrollCompleteView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = EnrollCompleteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ok, message, state = get_security_guardian().complete_enrollment(
            mode=serializer.validated_data.get("mode", "replace")
        )
        code = status.HTTP_200_OK if ok else status.HTTP_400_BAD_REQUEST
        return Response({"ok": ok, "detail": message, "security": state}, status=code)


class SecurityFaceResetView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        ok, message, state = get_security_guardian().reset_face_profile()
        code = status.HTTP_200_OK if ok else status.HTTP_403_FORBIDDEN
        return Response({"ok": ok, "detail": message, "security": state}, status=code)


class SecuritySettingsView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        serializer = SecuritySettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ok, message, state = get_security_guardian().update_settings(serializer.validated_data)
        code = status.HTTP_200_OK if ok else status.HTTP_403_FORBIDDEN
        return Response({"ok": ok, "detail": message, "security": state}, status=code)
