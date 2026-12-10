import { http } from "./http";
import { slugTitle } from "@/lib/utils";

function randomId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function normalizeConversation(item, fallbackTitle = "New conversation") {
  return {
    id: String(item?.id ?? randomId()),
    title: item?.title || fallbackTitle,
    mode: item?.mode || "general",
    updatedAt: item?.updated_at || item?.updatedAt || new Date().toISOString(),
  };
}

function normalizeMessage(item, roleOverride, extras = {}) {
  if (typeof item === "string") {
    return {
      id: randomId(),
      role: roleOverride || "assistant",
      content: item,
      createdAt: new Date().toISOString(),
      status: "sent",
      ...extras,
    };
  }

  return {
    id: String(item?.id ?? randomId()),
    role: roleOverride || item?.role || item?.sender || "assistant",
    content: item?.content || item?.message || "",
    createdAt: item?.created_at || item?.createdAt || new Date().toISOString(),
    status: item?.status || "sent",
    metadata: item?.metadata || {},
    source: extras.source || item?.metadata?.reply_source || "",
    toolResults: extras.toolResults || [],
    retrievedMemories: extras.retrievedMemories || [],
  };
}

export async function fetchConversations() {
  const response = await http.get("/conversations/");
  const items = Array.isArray(response.data) ? response.data : response.data?.results || [];
  return items.map((item) => normalizeConversation(item));
}

export async function createConversation(initialMessage = "", options = {}) {
  const payload = {
    title: slugTitle(initialMessage),
    user_id: options.userId || "local-user",
    mode: options.mode || "general",
    memory_enabled: options.memoryEnabled ?? true,
  };
  const response = await http.post("/conversations/", payload);
  return normalizeConversation(response.data, payload.title);
}

export async function deleteRemoteConversation(conversationId) {
  const response = await http.delete(`/conversations/${conversationId}/`);
  return response.data;
}

export async function fetchMessages(conversationId) {
  const response = await http.get(`/conversations/${conversationId}/messages/`);
  const items = Array.isArray(response.data) ? response.data : response.data?.results || [];
  return items.map((item) => normalizeMessage(item));
}

export async function sendMessage({
  conversationId,
  content,
  sessionId,
  mode,
  userId = "local-user",
  memoryEnabled = true,
  memoryScope = "session",
}) {
  const response = await http.post("/chat/", {
    conversation_id: conversationId,
    user_id: userId,
    session_id: sessionId,
    mode,
    memory_enabled: memoryEnabled,
    memory_scope: memoryScope,
    message: content,
  });

  const data = response.data || {};

  return {
    conversation: normalizeConversation(
      data.conversation || { id: conversationId, title: slugTitle(content) },
      slugTitle(content),
    ),
    userMessage: normalizeMessage(data.user_message || { content }, "user"),
    assistantMessage: normalizeMessage(
      data.assistant_message ||
        data.reply ||
        data.message || {
          content: "I received your message, but the backend did not return a formatted reply.",
        },
      "assistant",
      {
        source: data.source || "",
        toolResults: Array.isArray(data.tool_results) ? data.tool_results : [],
        retrievedMemories: Array.isArray(data.retrieved_memories) ? data.retrieved_memories : [],
      },
    ),
  };
}

export async function transcribeAudio(audioBlob, language = "hinglish") {
  const formData = new FormData();
  const ext = audioBlob?.type?.includes("wav") ? "wav" : "webm";
  formData.append("audio", audioBlob, `voice-input.${ext}`);
  formData.append("language", language);

  const response = await http.post("/speech/transcribe/", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
    timeout: 45000,
  });

  return {
    text: response.data?.text || "",
    language: response.data?.language || language,
    duration: response.data?.duration ?? null,
  };
}

export async function fetchNotes() {
  const response = await http.get("/memory/notes/");
  return response.data?.notes || [];
}

export async function addNote(text, category = "note") {
  const response = await http.post("/memory/notes/", { text, category });
  return response.data;
}

export async function deleteNote(id) {
  const response = await http.delete(`/memory/notes/?id=${encodeURIComponent(id)}`);
  return response.data;
}

export async function fetchSystemTelemetry() {
  const response = await http.get("/system/telemetry/");
  return response.data || {};
}

export async function sendPassiveListenAudio(
  audioBlob,
  { language = "hinglish", requireWakeWord = true, listenMode = "smart" } = {},
) {
  const formData = new FormData();
  formData.append("audio", audioBlob, "passive-utterance.wav");
  formData.append("language", language);
  formData.append("require_wake_word", requireWakeWord ? "true" : "false");
  formData.append("listen_mode", listenMode);

  const response = await http.post("/speech/listen/", formData, {
    headers: { "Content-Type": "multipart/form-data" },
    timeout: 25000,
  });
  return response.data || {};
}

export async function fetchVoiceProfileStatus() {
  const response = await http.get("/speech/voice/status/");
  return response.data || {};
}

export async function enrollVoiceSample(audioBlob, reset = false) {
  const formData = new FormData();
  const ext = audioBlob?.type?.includes("wav") ? "wav" : "webm";
  formData.append("audio", audioBlob, `voice-enroll.${ext}`);
  formData.append("reset", reset ? "true" : "false");

  const response = await http.post("/speech/voice/enroll/", formData, {
    headers: { "Content-Type": "multipart/form-data" },
    timeout: 30000,
  });
  return response.data || {};
}

export async function completeVoiceEnrollment(mode = "replace") {
  const response = await http.post("/speech/voice/complete/", { mode });
  return response.data || {};
}

export async function resetVoiceProfile() {
  const response = await http.post("/speech/voice/reset/", {});
  return response.data || {};
}

export async function updateVoiceGuardSettings({ guardEnabled, threshold }) {
  const payload = {};
  if (guardEnabled !== undefined) payload.guard_enabled = guardEnabled;
  if (threshold !== undefined) payload.threshold = threshold;
  const response = await http.post("/speech/voice/settings/", payload);
  return response.data || {};
}
