from __future__ import annotations

from rest_framework import serializers

from .models import Conversation, Message


class ConversationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ["id", "user_id", "title", "mode", "memory_enabled", "created_at", "updated_at"]


class ConversationCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ["id", "user_id", "title", "mode", "memory_enabled"]


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ["id", "user_id", "session_id", "role", "content", "metadata", "created_at"]


class ChatRequestSerializer(serializers.Serializer):
    conversation_id = serializers.IntegerField(required=False)
    user_id = serializers.CharField(required=False, default="local-user", max_length=128)
    session_id = serializers.CharField(required=False, allow_blank=True, max_length=128)
    mode = serializers.CharField(required=False, default="general", max_length=64)
    memory_enabled = serializers.BooleanField(required=False, default=True)
    memory_scope = serializers.ChoiceField(
        choices=["session", "global"],
        required=False,
        default="session",
    )
    message = serializers.CharField()


class MemorySearchSerializer(serializers.Serializer):
    user_id = serializers.CharField(required=False, default="local-user", max_length=128)
    conversation_id = serializers.IntegerField(required=False)
    query = serializers.CharField()
    top_k = serializers.IntegerField(required=False, min_value=1, max_value=20, default=5)
    memory_scope = serializers.ChoiceField(
        choices=["session", "global"],
        required=False,
        default="global",
    )


class PinUnlockSerializer(serializers.Serializer):
    pin = serializers.CharField(max_length=64)


class PinSetSerializer(serializers.Serializer):
    new_pin = serializers.CharField(min_length=4, max_length=32)
    current_pin = serializers.CharField(required=False, allow_blank=True, default="", max_length=64)


class EnrollBeginSerializer(serializers.Serializer):
    reset_staging = serializers.BooleanField(required=False, default=True)


class EnrollSampleSerializer(serializers.Serializer):
    label = serializers.CharField(required=False, default="front", max_length=64)


class EnrollCompleteSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=["replace", "append"], required=False, default="replace")


class SecuritySettingsSerializer(serializers.Serializer):
    unlock_threshold = serializers.FloatField(required=False, min_value=0.30, max_value=0.72)
    keepalive_threshold = serializers.FloatField(required=False, min_value=0.25, max_value=0.68)
    absence_lock_seconds = serializers.FloatField(required=False, min_value=3.0, max_value=120.0)
    unlock_frames_required = serializers.IntegerField(required=False, min_value=1, max_value=6)
    intruder_frames_required = serializers.IntegerField(required=False, min_value=2, max_value=10)
    camera_index = serializers.IntegerField(required=False, min_value=0, max_value=10)
    lock_on_startup = serializers.BooleanField(required=False)
    continuous_guard_enabled = serializers.BooleanField(required=False)
    strict_liveness = serializers.BooleanField(required=False)
    liveness_mode = serializers.ChoiceField(choices=["challenge", "passive", "off"], required=False)
