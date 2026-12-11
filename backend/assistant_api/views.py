from __future__ import annotations

import json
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
from .proactive import get_proactive_engine, parse_reminder_request, parse_repeat_from_text
from .security import get_security_guardian
from .workspace_features import (
    build_scrubbed_diagnostics,
    get_background_agent_manager,
    get_job_store,
    get_skill_library,
)
from .speech import SpeechTranscriptionService
from .speech_guard import (
    decode_audio_to_16k_mono,
    get_always_on_speech_service,
    get_windows_mic_status,
    unmute_windows_mic,
)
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
        svc = get_assistant_service()
        provider = settings.VORTEX_LLM_PROVIDER or "fallback"
        llm_online = False
        llm_model = ""
        if svc.provider is not None:
            provider = svc.provider.name
            if hasattr(svc.provider, "check_health"):
                info = svc.provider.check_health(timeout=0.7)
                llm_online = bool(info.get("online"))
                llm_model = str(info.get("model") or "")
            else:
                llm_online = True
                llm_model = str(getattr(svc.provider, "model", "") or "")
        return Response(
            {
                "status": "ok",
                "api_version": 13,
                "provider": provider,
                "llm_online": llm_online,
                "llm_model": llm_model,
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


def _prepare_chat_turn(request):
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
        return None, Response({"detail": "conversation does not belong to this user"}, status=status.HTTP_404_NOT_FOUND)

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
    return {
        "conversation": conversation,
        "user_message": user_message,
        "user_text": user_text,
        "user_id": user_id,
        "requested_session_id": requested_session_id,
        "mode": mode,
        "memory_enabled": memory_enabled,
        "memory_scope": memory_scope,
        "history": history,
        "assistant_service": assistant_service,
    }, None


def _finalize_chat_turn(turn: dict, reply) -> dict:
    conversation = turn["conversation"]
    user_message = turn["user_message"]
    user_text = turn["user_text"]
    user_id = turn["user_id"]
    requested_session_id = turn["requested_session_id"]
    mode = turn["mode"]
    memory_enabled = turn["memory_enabled"]
    memory_scope = turn["memory_scope"]
    assistant_service = turn["assistant_service"]

    metadata = {
        "mode": mode,
        "memory_enabled": memory_enabled,
        "memory_scope": memory_scope,
        "reply_source": reply.source,
        "retrieved_message_ids": [item.message_id for item in reply.retrieved_memories],
        "tools_used": [tool.name for tool in reply.tool_results if tool.success],
    }
    raw_conf = getattr(reply, "confirmation_pending", None)
    confirmation_pending = raw_conf if isinstance(raw_conf, dict) else None
    if confirmation_pending:
        metadata["confirmation_pending"] = confirmation_pending

    raw_teach = getattr(reply, "teach_pending", None)
    teach_pending = raw_teach if isinstance(raw_teach, dict) else None
    if teach_pending:
        metadata["teach_pending"] = teach_pending
        if teach_pending.get("annotations") and "screen_annotations" not in metadata:
            metadata["screen_annotations"] = teach_pending["annotations"]

    for tool in reply.tool_results:
        for item in tool.data or []:
            if isinstance(item, dict):
                if item.get("diagram") and "diagram" not in metadata:
                    metadata["diagram"] = item["diagram"]
                if item.get("annotations") and "screen_annotations" not in metadata:
                    metadata["screen_annotations"] = item["annotations"]

    assistant_message = Message.objects.create(
        conversation=conversation,
        user_id=user_id,
        session_id=requested_session_id or str(conversation.id),
        role=Message.ROLE_ASSISTANT,
        content=reply.content,
        embedding=None,
        metadata=metadata,
    )

    if memory_enabled:
        _schedule_message_embeddings(
            [(user_message.pk, user_text), (assistant_message.pk, reply.content)],
            assistant_service,
        )

    return {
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
        "confirmation_pending": confirmation_pending,
        "teach_pending": teach_pending,
    }


class ChatView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked

        turn, error_response = _prepare_chat_turn(request)
        if error_response is not None:
            return error_response

        reply = turn["assistant_service"].build_reply(
            user_text=turn["user_text"],
            history=turn["history"],
            user_id=turn["user_id"],
            conversation_id=turn["conversation"].id,
            mode=turn["mode"],
            memory_enabled=turn["memory_enabled"],
            memory_scope=turn["memory_scope"],
            exclude_message_ids=[turn["user_message"].pk],
        )
        response_data = _finalize_chat_turn(turn, reply)
        return Response(response_data, status=status.HTTP_201_CREATED)


class ChatStreamView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked

        turn, error_response = _prepare_chat_turn(request)
        if error_response is not None:
            return error_response

        def _event_stream():
            try:
                yield json.dumps(
                    {
                        "type": "start",
                        "conversation": ConversationSerializer(turn["conversation"]).data,
                        "user_message": MessageSerializer(turn["user_message"]).data,
                    }
                ) + "\n"

                stream = turn["assistant_service"].stream_reply(
                    user_text=turn["user_text"],
                    history=turn["history"],
                    user_id=turn["user_id"],
                    conversation_id=turn["conversation"].id,
                    mode=turn["mode"],
                    memory_enabled=turn["memory_enabled"],
                    memory_scope=turn["memory_scope"],
                    exclude_message_ids=[turn["user_message"].pk],
                )
                for event in stream:
                    kind = event.get("type")
                    if kind == "activity":
                        yield json.dumps(event) + "\n"
                    elif kind == "delta":
                        yield json.dumps({"type": "delta", "text": event.get("text", "")}) + "\n"
                    elif kind == "done":
                        close_old_connections()
                        payload = _finalize_chat_turn(turn, event["reply"])
                        yield json.dumps({"type": "done", "payload": payload}) + "\n"
            except Exception as exc:
                yield json.dumps({"type": "error", "detail": str(exc) or "Streaming failed"}) + "\n"
            finally:
                close_old_connections()

        response = StreamingHttpResponse(_event_stream(), content_type="application/x-ndjson")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response


class ProactiveEventsView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        try:
            since = max(0, int(request.query_params.get("since", "0") or 0))
        except ValueError:
            since = 0
        events = get_proactive_engine().get_events_since(since_id=since)
        last_id = int(events[-1]["id"]) if events else since
        return Response({"events": events, "last_id": last_id})


class RemindersView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        include_fired = str(request.query_params.get("include_fired", "false")).lower() == "true"
        reminders = [item.to_dict() for item in get_proactive_engine().list_reminders(include_fired=include_fired)]
        return Response({"reminders": reminders})

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        raw_message = str(request.data.get("message") or request.data.get("raw") or "").strip()
        repeat_rule = str(request.data.get("repeat") or "").strip()
        if raw_message:
            parsed = parse_reminder_request(raw_message)
            if not parsed:
                return Response(
                    {"detail": "Could not parse reminder time. Try e.g. 'Remind me in 20 minutes to stretch'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            text, trigger_at, due_label = parsed
            if not repeat_rule:
                repeat_rule = parse_repeat_from_text(raw_message)
        else:
            text = str(request.data.get("text") or "").strip()
            try:
                trigger_at = float(request.data.get("trigger_at"))
            except (TypeError, ValueError):
                return Response({"detail": "Provide 'message' or valid 'text' and 'trigger_at'."}, status=status.HTTP_400_BAD_REQUEST)
            due_label = str(request.data.get("due_label") or "").strip()
            if not text:
                return Response({"detail": "Reminder text cannot be empty."}, status=status.HTTP_400_BAD_REQUEST)

        item = get_proactive_engine().add_reminder(text=text, trigger_at=trigger_at, due_label=due_label, repeat=repeat_rule)
        return Response({"ok": True, "reminder": item.to_dict()}, status=status.HTTP_201_CREATED)

    def delete(self, request, reminder_id: str | None = None):
        locked = _locked_response()
        if locked is not None:
            return locked
        target_id = str(reminder_id or request.query_params.get("id") or request.data.get("id") or "").strip()
        if not target_id:
            return Response({"detail": "Reminder id is required."}, status=status.HTTP_400_BAD_REQUEST)
        deleted = get_proactive_engine().delete_reminder(target_id)
        if not deleted:
            return Response({"detail": "Reminder not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"ok": True, "deleted_id": target_id})


class ReminderSnoozeView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request, reminder_id: str):
        locked = _locked_response()
        if locked is not None:
            return locked
        try:
            minutes = float(request.data.get("minutes", 10.0) or 10.0)
        except (TypeError, ValueError):
            minutes = 10.0
        updated = get_proactive_engine().snooze_reminder(reminder_id, minutes=minutes)
        if updated is None:
            return Response({"detail": "Reminder not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"ok": True, "reminder": updated.to_dict()})


class FocusModeView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        return Response(get_proactive_engine().get_focus_status())

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        action = str(request.data.get("action") or "start").lower()
        pe = get_proactive_engine()
        if action == "stop":
            return Response({"ok": True, **pe.stop_focus_block()})
        try:
            minutes = float(request.data.get("minutes", 25.0) or 25.0)
        except (TypeError, ValueError):
            minutes = 25.0
        task = str(request.data.get("task") or "Focused work").strip()
        distractions = request.data.get("distractions")
        dist_list = distractions if isinstance(distractions, list) else None
        status_obj = pe.start_focus_block(minutes=minutes, task=task, distractions=dist_list)
        return Response({"ok": True, **status_obj})


class DailyBriefingView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        return Response(get_proactive_engine().build_daily_briefing())


class SkillsView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        return Response({"skills": get_skill_library().list_skills()})

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        name = str(request.data.get("name") or "").strip()
        description = str(request.data.get("description") or "").strip()
        steps = str(request.data.get("steps") or "").strip()
        try:
            skill = get_skill_library().save_skill(name=name, description=description, steps=steps)
            return Response({"ok": True, "skill": skill}, status=status.HTTP_201_CREATED)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        slug = str(request.query_params.get("slug") or request.data.get("slug") or "").strip()
        if not slug or not get_skill_library().delete_skill(slug):
            return Response({"detail": "Skill not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"ok": True, "deleted": slug})


class BackgroundAgentsView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        return Response({"agents": get_background_agent_manager().list_runs()})

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        title = str(request.data.get("title") or "").strip()
        brief = str(request.data.get("brief") or "").strip()
        agent_type = str(request.data.get("type") or "researcher").strip().lower()
        try:
            run = get_background_agent_manager().launch(title=title or brief[:48], brief=brief, agent_type=agent_type)
            return Response({"ok": True, "agent": run}, status=status.HTTP_201_CREATED)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)


class BackgroundAgentOpenView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        target = str(request.data.get("path") or "").strip()
        if not target or not get_background_agent_manager().open_artifact(target):
            return Response({"detail": "Agent file or folder not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"ok": True})


class ScheduledJobsView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        return Response({"jobs": get_job_store().list_jobs()})

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        action = str(request.data.get("action") or "create").lower()
        store = get_job_store()
        if action == "toggle":
            job = store.toggle_pause(str(request.data.get("id") or ""))
            if not job:
                return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
            return Response({"ok": True, "job": job})

        title = str(request.data.get("title") or "").strip()
        brief = str(request.data.get("brief") or "").strip()
        repeat = str(request.data.get("repeat") or "").strip()
        raw_due = request.data.get("due_ts")
        if raw_due is not None:
            try:
                due_ts = float(raw_due)
            except (TypeError, ValueError):
                due_ts = time.time() + 3600.0
        else:
            parsed = parse_reminder_request(str(request.data.get("when") or brief or "in 1 hour"))
            due_ts = parsed[1] if parsed else time.time() + 3600.0
            if not repeat:
                repeat = parse_repeat_from_text(str(request.data.get("when") or brief))
        try:
            job = store.add_job(title=title, brief=brief, due_ts=due_ts, repeat=repeat)
            return Response({"ok": True, "job": job}, status=status.HTTP_201_CREATED)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        job_id = str(request.query_params.get("id") or request.data.get("id") or "").strip()
        if not job_id or not get_job_store().remove_job(job_id):
            return Response({"detail": "Job not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"ok": True, "deleted": job_id})


class ScreenRegionAskView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        try:
            x = int(request.data.get("x", 0))
            y = int(request.data.get("y", 0))
            w = int(request.data.get("w", 240))
            h = int(request.data.get("h", 160))
        except (TypeError, ValueError):
            return Response({"detail": "Valid x, y, w, h coordinates are required."}, status=status.HTTP_400_BAD_REQUEST)
        question = str(request.data.get("question") or "Explain what is shown in this selected screen area.").strip()
        user_id = str(request.data.get("user_id") or "local-user")

        from .adaptive_screen_agent import is_circled_region_action_query, plan_circled_region_action
        from .tools.screen_observer import ScreenObserverTool

        is_action = is_circled_region_action_query(question)
        region_info = ScreenObserverTool().observe_region(
            x=x,
            y=y,
            w=w,
            h=h,
            query=question,
            include_vision=not is_action,
        )
        svc = get_assistant_service()

        if is_action:
            planned = plan_circled_region_action(
                x=x,
                y=y,
                w=w,
                h=h,
                question=question,
                region_info=region_info,
            )
            mode = planned.get("mode")
            if mode == "action_done":
                return Response(
                    {
                        "ok": True,
                        "executed": bool(planned.get("executed")),
                        "answer": planned.get("answer") or "Completed circled region action.",
                        "region": region_info,
                    }
                )
            if mode == "needs_confirmation":
                conf_payload = svc.register_pending_region_action(
                    user_id=user_id,
                    region_action=planned["region_action"],
                    query=planned["query"],
                    reasons=planned.get("reasons"),
                )
                return Response(
                    {
                        "ok": True,
                        "executed": False,
                        "answer": f"Ready to {planned['query']}. Click Approve or say 'confirm' to send it.",
                        "confirmation_pending": conf_payload,
                        "region": region_info,
                    }
                )

        ocr_text = (region_info.get("ocr_text") or "").strip()
        vision_text = (region_info.get("vision_analysis") or "").strip()
        answer = vision_text
        if not answer and ocr_text:
            qa_system_prompt = (
                "You are answering strictly about a user-selected screen box. "
                "Base your response ONLY on the extracted OCR text inside that box. "
                "Do not invent unrelated advice or medical suggestions."
            )
            context_prompt = (
                f"User circled screen region ({w}x{h}) at ({x},{y}) and asked: {question}\n"
                f"Extracted visible OCR text:\n{ocr_text}\n"
            )
            if svc.provider is not None:
                try:
                    answer = svc.provider.generate(qa_system_prompt, context_prompt)
                except Exception:
                    answer = ""
            if not answer:
                answer = f"Captured region text: {ocr_text[:400]}"
        elif not answer:
            answer = "Captured the selected screen area, though no clear text was readable inside it."

        return Response({"ok": True, "answer": answer, "region": region_info})


class TeachByClickView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        try:
            x = int(request.data.get("x"))
            y = int(request.data.get("y"))
        except (TypeError, ValueError):
            return Response({"detail": "Valid physical x and y coordinates are required."}, status=status.HTTP_400_BAD_REQUEST)

        goal = str(request.data.get("goal") or "").strip()
        label = str(request.data.get("label") or "").strip()
        user_id = str(request.data.get("user_id") or "local-user")
        execute_now = bool(request.data.get("execute_now", True))
        conv_id = request.data.get("conversation_id")

        from .adaptive_screen_agent import AdaptiveScreenAgent

        svc = get_assistant_service()
        pending = svc.clear_pending_teach(user_id)
        if not goal and isinstance(pending, dict):
            goal = str(pending.get("goal") or "")

        pol = svc.tool_registry.executor.policy.evaluate(query=goal or label or "click", tool_name="desktop_input_control")
        if not pol.allowed:
            return Response({"detail": "; ".join(pol.reasons)}, status=status.HTTP_403_FORBIDDEN)

        res = AdaptiveScreenAgent().apply_teach_click(
            x=x,
            y=y,
            goal=goal or "screen action",
            label=label,
            execute_now=execute_now and not pol.requires_confirmation,
            confirmed=False,
        )

        assistant_msg_data = None
        if conv_id:
            try:
                conv = Conversation.objects.filter(pk=int(conv_id), user_id=user_id).first()
                if conv is not None:
                    msg = Message.objects.create(
                        conversation=conv,
                        user_id=user_id,
                        session_id=str(conv.id),
                        role=Message.ROLE_ASSISTANT,
                        content=res["summary"],
                        embedding=None,
                        metadata={"reply_source": "teach_click", "learned_procedure": res["procedure"]["id"]},
                    )
                    assistant_msg_data = MessageSerializer(msg).data
            except Exception:
                assistant_msg_data = None

        return Response({**res, "assistant_message": assistant_msg_data})


class LearnedProceduresView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        from .adaptive_screen_agent import get_learned_skill_store

        return Response({"procedures": get_learned_skill_store().list_procedures()})

    def delete(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        proc_id = str(request.query_params.get("id") or request.data.get("id") or "").strip()
        if not proc_id:
            return Response({"detail": "Procedure id is required."}, status=status.HTTP_400_BAD_REQUEST)
        from .adaptive_screen_agent import get_learned_skill_store

        deleted = get_learned_skill_store().delete_procedure(proc_id)
        if not deleted:
            return Response({"detail": "Procedure not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"ok": True, "deleted": proc_id})


class DiagnosticsExportView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        return Response(build_scrubbed_diagnostics())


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


class SpeechFollowupView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked

        raw_seconds = request.data.get("seconds")
        try:
            seconds = max(5.0, min(45.0, float(raw_seconds))) if raw_seconds is not None else None
        except (TypeError, ValueError):
            seconds = None
        svc = get_always_on_speech_service()
        duration = svc.extend_followup(seconds)
        return Response(
            {
                "ok": True,
                "followup_active": svc.is_followup_active(),
                "followup_seconds_remaining": round(duration, 1),
            }
        )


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
        return Response({"ok": ok, "detail": message, "voice": state, "mic": get_windows_mic_status()}, status=code)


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
        return Response({"ok": ok, "detail": message, "voice": state, "mic": get_windows_mic_status()}, status=code)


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


class MicStatusView(APIView):
    authentication_classes = []
    permission_classes = []

    def get(self, request):
        return Response(get_windows_mic_status())


class MicUnmuteView(APIView):
    authentication_classes = []
    permission_classes = []

    def post(self, request):
        locked = _locked_response()
        if locked is not None:
            return locked
        mic = unmute_windows_mic()
        ok = not bool(mic.get("muted"))
        detail = (
            f"Windows microphone unmuted ({mic.get('volume_percent') or 80:.0f}% gain)."
            if ok
            else "Windows still reports the microphone muted — release the physical mute switch on your mic/headset or check Windows Sound Settings."
        )
        return Response({"ok": ok, "detail": detail, "mic": mic})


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
