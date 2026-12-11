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
    confirmationPending: extras.confirmationPending ?? item?.metadata?.confirmation_pending ?? null,
    teachPending: extras.teachPending ?? item?.metadata?.teach_pending ?? null,
    streaming: Boolean(extras.streaming),
  };
}

export async function fetchConversations() {
  const response = await http.get("/conversations/");
  const items = Array.isArray(response.data) ? response.data : response.data?.results || [];
  return items.map((item) => normalizeConversation(item));
}

export async function fetchHealthStatus() {
  const response = await http.get("/health/", { timeout: 2500 });
  return response.data || {};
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

function formatChatPayload(data, fallbackTitle = "New conversation") {
  const payload = data || {};
  return {
    conversation: normalizeConversation(
      payload.conversation || { title: fallbackTitle },
      fallbackTitle,
    ),
    userMessage: normalizeMessage(payload.user_message || { content: "" }, "user"),
    assistantMessage: normalizeMessage(
      payload.assistant_message ||
        payload.reply ||
        payload.message || {
          content: "I received your message, but the backend did not return a formatted reply.",
        },
      "assistant",
      {
        source: payload.source || "",
        toolResults: Array.isArray(payload.tool_results) ? payload.tool_results : [],
        retrievedMemories: Array.isArray(payload.retrieved_memories) ? payload.retrieved_memories : [],
        confirmationPending: payload.confirmation_pending || null,
        teachPending: payload.teach_pending || null,
      },
    ),
    confirmationPending: payload.confirmation_pending || null,
    teachPending: payload.teach_pending || null,
  };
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

  return formatChatPayload(response.data, slugTitle(content));
}

export async function sendMessageStream({
  conversationId,
  content,
  sessionId,
  mode,
  userId = "local-user",
  memoryEnabled = true,
  memoryScope = "session",
  onStart,
  onActivity,
  onDelta,
}) {
  const baseUrl = String(http.defaults.baseURL || "http://127.0.0.1:8000/api").replace(/\/+$/, "");
  const response = await fetch(`${baseUrl}/chat/stream/`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      conversation_id: conversationId,
      user_id: userId,
      session_id: sessionId,
      mode,
      memory_enabled: memoryEnabled,
      memory_scope: memoryScope,
      message: content,
    }),
  });

  if (!response.ok) {
    let detail = "Streaming request failed.";
    try {
      const errData = await response.json();
      detail = errData?.detail || errData?.message || detail;
    } catch {
      // Ignore invalid JSON body
    }
    throw new Error(detail);
  }

  if (!response.body) {
    return sendMessage({ conversationId, content, sessionId, mode, userId, memoryEnabled, memoryScope });
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let donePayload = null;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let nlIdx = buffer.indexOf("\n");
    while (nlIdx !== -1) {
      const line = buffer.slice(0, nlIdx).trim();
      buffer = buffer.slice(nlIdx + 1);
      if (line) {
        const event = JSON.parse(line);
        if (event.type === "start") {
          onStart?.({
            conversation: normalizeConversation(event.conversation || { id: conversationId }, slugTitle(content)),
            userMessage: normalizeMessage(event.user_message || { content }, "user"),
          });
        } else if (event.type === "activity") {
          onActivity?.(event);
        } else if (event.type === "delta" && event.text) {
          onDelta?.(event.text);
        } else if (event.type === "done") {
          donePayload = formatChatPayload(event.payload, slugTitle(content));
        } else if (event.type === "error") {
          throw new Error(event.detail || "Streaming error.");
        }
      }
      nlIdx = buffer.indexOf("\n");
    }
  }

  if (buffer.trim()) {
    const event = JSON.parse(buffer.trim());
    if (event.type === "done") {
      donePayload = formatChatPayload(event.payload, slugTitle(content));
    } else if (event.type === "error") {
      throw new Error(event.detail || "Streaming error.");
    }
  }

  if (!donePayload) {
    throw new Error("Stream ended before completion.");
  }
  return donePayload;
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

export async function extendSpeechFollowup(seconds = 24) {
  const response = await http.post("/speech/followup/", { seconds });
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

export async function fetchMicStatus() {
  const response = await http.get("/speech/mic/status/");
  return response.data || {};
}

export async function unmuteWindowsMic() {
  const response = await http.post("/speech/mic/unmute/", {});
  return response.data || {};
}

export async function fetchProactiveEvents(since = 0) {
  const response = await http.get(`/proactive/events/?since=${encodeURIComponent(since)}`);
  return response.data || { events: [], last_id: since };
}

export async function fetchReminders(includeFired = false) {
  const response = await http.get(`/proactive/reminders/?include_fired=${includeFired ? "true" : "false"}`);
  return response.data?.reminders || [];
}

export async function createReminder(payload) {
  const response = await http.post("/proactive/reminders/", payload);
  return response.data || {};
}

export async function deleteReminder(reminderId) {
  const response = await http.delete(`/proactive/reminders/${encodeURIComponent(reminderId)}/`);
  return response.data || {};
}

export async function snoozeReminder(reminderId, minutes = 10) {
  const response = await http.post(`/proactive/reminders/${encodeURIComponent(reminderId)}/snooze/`, { minutes });
  return response.data || {};
}

export async function fetchFocusStatus() {
  const response = await http.get("/focus/");
  return response.data || {};
}

export async function startFocusMode(payload = {}) {
  const response = await http.post("/focus/", { action: "start", ...payload });
  return response.data || {};
}

export async function stopFocusMode() {
  const response = await http.post("/focus/", { action: "stop" });
  return response.data || {};
}

export async function fetchDailyBriefing() {
  const response = await http.get("/briefing/");
  return response.data || {};
}

export async function fetchSkills() {
  const response = await http.get("/skills/");
  return response.data?.skills || [];
}

export async function saveSkill(payload) {
  const response = await http.post("/skills/", payload);
  return response.data || {};
}

export async function deleteSkill(slug) {
  const response = await http.delete(`/skills/?slug=${encodeURIComponent(slug)}`);
  return response.data || {};
}

export async function fetchBackgroundAgents() {
  const response = await http.get("/agents/");
  return response.data?.agents || [];
}

export async function launchBackgroundAgent(payload) {
  const response = await http.post("/agents/", payload);
  return response.data || {};
}

export async function openAgentArtifact(path) {
  const response = await http.post("/agents/open/", { path });
  return response.data || {};
}

export async function fetchScheduledJobs() {
  const response = await http.get("/jobs/");
  return response.data?.jobs || [];
}

export async function createScheduledJob(payload) {
  const response = await http.post("/jobs/", payload);
  return response.data || {};
}

export async function toggleScheduledJob(id) {
  const response = await http.post("/jobs/", { action: "toggle", id });
  return response.data || {};
}

export async function deleteScheduledJob(id) {
  const response = await http.delete(`/jobs/?id=${encodeURIComponent(id)}`);
  return response.data || {};
}

export async function askScreenRegion({ x, y, w, h, question = "" }) {
  const response = await http.post("/screen/region-ask/", { x, y, w, h, question }, { timeout: 45000 });
  return response.data || {};
}

export async function exportScrubbedDiagnostics() {
  const response = await http.get("/diagnostics/export/");
  return response.data || {};
}

export async function teachByScreenClick({
  x,
  y,
  goal = "",
  label = "",
  conversationId = null,
  executeNow = true,
  userId = "local-user",
}) {
  const response = await http.post("/screen/teach-click/", {
    x,
    y,
    goal,
    label,
    conversation_id: conversationId,
    execute_now: executeNow,
    user_id: userId,
  });
  const data = response.data || {};
  return {
    ...data,
    assistantMessage: data.assistant_message ? normalizeMessage(data.assistant_message, "assistant") : null,
  };
}

export async function fetchLearnedProcedures() {
  const response = await http.get("/procedures/");
  return response.data?.procedures || [];
}

export async function deleteLearnedProcedure(id) {
  const response = await http.delete(`/procedures/?id=${encodeURIComponent(id)}`);
  return response.data || {};
}
