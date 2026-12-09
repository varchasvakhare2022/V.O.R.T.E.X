from django.contrib import admin

from .models import Conversation, Message


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "user_id", "title", "mode", "memory_enabled", "updated_at")
    list_filter = ("mode", "memory_enabled")
    search_fields = ("title", "user_id")


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation", "user_id", "session_id", "role", "created_at")
    list_filter = ("role",)
    search_fields = ("content", "user_id", "session_id")
