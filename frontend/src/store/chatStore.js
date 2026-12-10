import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import {
  createConversation as createConversationRequest,
  deleteRemoteConversation,
  fetchConversations,
  fetchHealthStatus,
  fetchMessages,
  sendMessageStream,
} from "@/services/chatService";
import { slugTitle } from "@/lib/utils";

function randomId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

const DEFAULT_SESSIONS = [
  {
    id: "general",
    icon: "⚡",
    title: "General",
    description: "All-purpose personal assistant, daily tasks, web & system control.",
    pinned: true,
    quickActions: ["Check battery & RAM", "Search the web for AI news"],
  },
  {
    id: "desktop",
    icon: "🖥️",
    title: "Desktop Control",
    description: "Launch apps, manage windows, clipboard, audio, brightness, screen.",
    pinned: true,
    quickActions: ["Open Chrome", "What is on my screen?"],
  },
  {
    id: "coding",
    icon: "🧠",
    title: "Coding",
    description: "Codebase exploration, debugging, architecture, file reading.",
    pinned: true,
    quickActions: ["Inspect project context", "Read README.md"],
  },
  {
    id: "learning",
    icon: "📚",
    title: "Research & Study",
    description: "Deep research, Wikipedia synthesis, stock & factual lookup.",
    pinned: false,
    quickActions: ["Deep research on WebAssembly", "Price of Tesla stock"],
  },
];

const DEFAULT_SUGGESTIONS = [
  "Explain a concept",
  "Debug code",
  "Summarize text",
  "Ask anything",
];

function buildStarterMessages(sessionTitle) {
  return [
    {
      id: randomId(),
      role: "assistant",
      content: `Ready in ${sessionTitle} workspace. Ask anything, control your laptop, search the web, inspect files, or manage memory.`,
      createdAt: new Date().toISOString(),
      status: "sent",
      toolResults: [],
      retrievedMemories: [],
    },
  ];
}

function mergeSessionMeta(existing, incoming) {
  const byId = new Map(existing.map((session) => [session.id, session]));
  for (const session of incoming) {
    byId.set(session.id, {
      ...byId.get(session.id),
      ...session,
    });
  }
  return Array.from(byId.values());
}

function createSessionPayload(partial) {
  const id = partial.id || randomId();
  return {
    id,
    icon: partial.icon || "✦",
    title: partial.title || "New Thread",
    description: partial.description || "Focused workspace for a specific task thread.",
    pinned: Boolean(partial.pinned),
    quickActions: partial.quickActions || DEFAULT_SUGGESTIONS.slice(0, 2),
    conversationId: partial.conversationId || null,
    updatedAt: partial.updatedAt || new Date().toISOString(),
  };
}

function inferInitialActivity(content) {
  const q = String(content || "").trim();
  const low = q.toLowerCase();
  const isSearch = /\b(search|google|look up|find online|news|price|weather|wikipedia|latest|who is|what is|explain)\b/.test(low);
  const isAction = /\b(open|launch|close|click|press|type|scroll|volume|brightness|battery|ram|window|screenshot|screen)\b/.test(low);
  return {
    active: true,
    phase: isSearch ? "tool_start" : "thinking",
    form: isSearch ? "search" : isAction ? "reticle" : "sphere",
    kind: isSearch ? "web" : isAction ? "app" : "thought",
    glyph: isSearch ? "bolt" : null,
    label: isSearch ? "Searching the web" : isAction ? "Driving desktop pipeline" : "Thinking...",
    detail: q.slice(0, 120),
    steps: isSearch || isAction ? [{ index: 0, label: isSearch ? "Searching the web" : "Driving command", detail: q.slice(0, 90), state: "now" }] : [],
    sources: [],
    startedAt: Date.now(),
    doneAt: null,
  };
}

function reduceActivityEvent(prev, ev) {
  const base = prev || { steps: [], sources: [], startedAt: Date.now() };
  const steps = [...(base.steps || [])];
  if (ev.phase === "plan" && Array.isArray(ev.steps)) {
    return {
      ...base,
      active: true,
      phase: "plan",
      steps: ev.steps.map((s, i) => ({
        index: s.index ?? i,
        tool: s.tool,
        label: s.label,
        detail: s.detail,
        form: s.form,
        kind: s.kind,
        state: i === 0 ? "now" : "pending",
      })),
    };
  }
  if (ev.phase === "tool_start") {
    const idx = ev.step_index ?? 0;
    while (steps.length <= idx) {
      steps.push({ index: steps.length, label: ev.label, detail: ev.detail, state: "pending" });
    }
    steps[idx] = {
      ...steps[idx],
      tool: ev.tool,
      label: ev.label || steps[idx].label,
      detail: ev.detail || steps[idx].detail,
      form: ev.form,
      kind: ev.kind,
      state: "now",
    };
    return {
      ...base,
      active: true,
      phase: "tool_start",
      form: ev.form || "reticle",
      kind: ev.kind || "tool",
      glyph: ev.kind === "web" ? "bolt" : null,
      label: ev.label || "Running command",
      detail: ev.detail || base.detail,
      steps,
    };
  }
  if (ev.phase === "tool_done") {
    const idx = ev.step_index ?? 0;
    if (steps[idx]) {
      steps[idx] = {
        ...steps[idx],
        state: ev.success === false ? "bad" : "ok",
        summary: ev.summary || "",
      };
    }
    const mergedSources = [...(base.sources || [])];
    for (const src of ev.sources || []) {
      if (src?.url && !mergedSources.some((x) => x.url === src.url)) {
        mergedSources.push(src);
      }
    }
    return {
      ...base,
      steps,
      sources: mergedSources.slice(0, 6),
    };
  }
  return {
    ...base,
    active: true,
    phase: ev.phase || base.phase,
    form: ev.form || base.form || "sphere",
    kind: ev.kind || base.kind,
    label: ev.label || base.label,
    detail: ev.detail || base.detail,
  };
}

let liveActivityClearTimer = null;

export const useChatStore = create(
  persist(
    (set, get) => ({
      sessions: DEFAULT_SESSIONS.map((session) =>
        createSessionPayload({ ...session, updatedAt: new Date().toISOString() }),
      ),
      activeSessionId: DEFAULT_SESSIONS[0].id,
      messagesBySession: {
        general: buildStarterMessages("General"),
        desktop: buildStarterMessages("Desktop Control"),
        coding: buildStarterMessages("Coding"),
        learning: buildStarterMessages("Research & Study"),
      },
      remoteConversations: [],
      latestLiveReply: null,
      streamingReply: null,
      liveActivity: null,
      isHydrating: false,
      isLoadingMessages: false,
      isSending: false,
      typingSessionId: null,
      error: null,
      connectionLabel: "Local cache",
      globalSearchQuery: "",

      hydrateSessions: async () => {
        set({ isHydrating: true, error: null });
        try {
          const [remote, health] = await Promise.all([
            fetchConversations(),
            fetchHealthStatus().catch(() => null),
          ]);
          const llmLabel = health?.llm_online
            ? `${health.provider || "llm"}: ${health.llm_model || "ready"}`
            : health?.provider
              ? `${health.provider} offline`
              : "API online";
          set((state) => {
            const merged = state.sessions.map((session) => {
              const match = remote.find((r) => String(r.id) === String(session.conversationId));
              return match
                ? {
                    ...session,
                    updatedAt: match.updatedAt,
                  }
                : session;
            });

            return {
              sessions: mergeSessionMeta(merged, []),
              remoteConversations: remote,
              isHydrating: false,
              connectionLabel: llmLabel,
            };
          });
        } catch (error) {
          set({
            isHydrating: false,
            error: error.message,
            connectionLabel: "Offline mode",
          });
        }
      },

      selectSession: async (sessionId) => {
        const session = get().sessions.find((item) => item.id === sessionId);
        set({ activeSessionId: sessionId, error: null });
        if (!session?.conversationId) {
          return;
        }

        const existingMessages = get().messagesBySession[sessionId];
        if (existingMessages?.length > 1) {
          return;
        }

        set({ isLoadingMessages: true });
        try {
          const messages = await fetchMessages(session.conversationId);
          set((state) => ({
            messagesBySession: {
              ...state.messagesBySession,
              [sessionId]: messages.length ? messages : state.messagesBySession[sessionId],
            },
            isLoadingMessages: false,
            connectionLabel: "API online",
          }));
        } catch (error) {
          set({
            isLoadingMessages: false,
            error: error.message,
            connectionLabel: "Offline mode",
          });
        }
      },

      createSession: () => {
        const session = createSessionPayload({
          icon: "⚡",
          title: "New Session",
          description: "Fresh context for a new line of thought.",
          quickActions: DEFAULT_SUGGESTIONS.slice(0, 2),
        });

        set((state) => ({
          sessions: [session, ...state.sessions],
          activeSessionId: session.id,
          messagesBySession: {
            ...state.messagesBySession,
            [session.id]: buildStarterMessages(session.title),
          },
          error: null,
        }));
      },

      deleteSession: async (sessionId) => {
        const target = get().sessions.find((s) => s.id === sessionId);
        if (!target || target.pinned) return;

        if (target.conversationId) {
          try {
            await deleteRemoteConversation(target.conversationId);
          } catch {
            // Continue removing local session entry
          }
        }

        set((state) => {
          const remaining = state.sessions.filter((s) => s.id !== sessionId);
          const nextActive =
            state.activeSessionId === sessionId ? remaining[0]?.id || "general" : state.activeSessionId;
          const nextMessages = { ...state.messagesBySession };
          delete nextMessages[sessionId];
          return {
            sessions: remaining,
            activeSessionId: nextActive,
            messagesBySession: nextMessages,
          };
        });
      },

      clearUnpinnedSessions: () => {
        set((state) => {
          const pinnedIds = new Set(DEFAULT_SESSIONS.map((s) => s.id));
          const keptSessions = DEFAULT_SESSIONS.map((def) => {
            const existing = state.sessions.find((s) => s.id === def.id);
            return existing
              ? { ...createSessionPayload({ ...def, ...existing, pinned: true }) }
              : createSessionPayload({ ...def, updatedAt: new Date().toISOString() });
          });
          const nextMessages = {};
          for (const s of keptSessions) {
            nextMessages[s.id] = state.messagesBySession[s.id] || buildStarterMessages(s.title);
          }
          return {
            sessions: keptSessions,
            activeSessionId: pinnedIds.has(state.activeSessionId) ? state.activeSessionId : "general",
            messagesBySession: nextMessages,
          };
        });
      },

      setGlobalSearchQuery: (query) => set({ globalSearchQuery: query }),

      sendCurrentMessage: async (content) => {
        const { activeSessionId, sessions, messagesBySession } = get();
        const activeSession = sessions.find((item) => item.id === activeSessionId);
        if (!activeSession) return;

        const optimisticUserMessage = {
          id: randomId(),
          role: "user",
          content,
          createdAt: new Date().toISOString(),
          status: "sending",
        };
        const streamKey = randomId();
        let accumulatedText = "";
        let streamInserted = false;

        if (liveActivityClearTimer) {
          clearTimeout(liveActivityClearTimer);
          liveActivityClearTimer = null;
        }
        set((state) => ({
          isSending: true,
          typingSessionId: activeSessionId,
          error: null,
          streamingReply: null,
          liveActivity: inferInitialActivity(content),
          sessions: state.sessions.map((session) =>
            session.id === activeSessionId
              ? {
                  ...session,
                  title:
                    session.title === "New Session" ? slugTitle(content) : session.title,
                  updatedAt: new Date().toISOString(),
                }
              : session,
          ),
          messagesBySession: {
            ...state.messagesBySession,
            [activeSessionId]: [
              ...(state.messagesBySession[activeSessionId] || messagesBySession[activeSessionId] || []),
              optimisticUserMessage,
            ],
          },
        }));

        try {
          let conversationId = activeSession.conversationId;
          if (!conversationId) {
            const created = await createConversationRequest(content, {
              userId: "local-user",
              mode: activeSession.id,
              memoryEnabled: true,
            });
            conversationId = created.id;
            set((state) => ({
              sessions: state.sessions.map((session) =>
                session.id === activeSessionId
                  ? {
                      ...session,
                      conversationId,
                      title: session.pinned ? session.title : created.title || session.title,
                      updatedAt: created.updatedAt || new Date().toISOString(),
                    }
                  : session,
              ),
              remoteConversations: [created, ...state.remoteConversations],
            }));
          }

          const result = await sendMessageStream({
            conversationId,
            content,
            sessionId: activeSession.id,
            mode: activeSession.id,
            userId: "local-user",
            memoryEnabled: true,
            memoryScope: "global",
            onStart: (startData) => {
              if (!startData?.userMessage) return;
              set((state) => ({
                messagesBySession: {
                  ...state.messagesBySession,
                  [activeSessionId]: (state.messagesBySession[activeSessionId] || []).map((message) =>
                    message.id === optimisticUserMessage.id
                      ? { ...startData.userMessage, status: "sent" }
                      : message,
                  ),
                },
              }));
            },
            onActivity: (ev) => {
              set((state) => ({
                liveActivity: reduceActivityEvent(state.liveActivity, ev),
              }));
            },
            onDelta: (chunk) => {
              if (!chunk) return;
              accumulatedText += chunk;
              set((state) => {
                const currentList = state.messagesBySession[activeSessionId] || [];
                let nextList;
                if (!streamInserted) {
                  streamInserted = true;
                  nextList = [
                    ...currentList,
                    {
                      id: streamKey,
                      role: "assistant",
                      content: accumulatedText,
                      createdAt: new Date().toISOString(),
                      status: "sent",
                      streaming: true,
                      toolResults: [],
                      retrievedMemories: [],
                    },
                  ];
                } else {
                  nextList = currentList.map((msg) =>
                    msg.id === streamKey ? { ...msg, content: accumulatedText, streaming: true } : msg,
                  );
                }
                return {
                  typingSessionId: null,
                  liveActivity: state.liveActivity
                    ? {
                        ...state.liveActivity,
                        phase: "streaming",
                        form: "sphere",
                        label: state.liveActivity.kind === "web" ? "From the web" : "Composing reply",
                        steps: (state.liveActivity.steps || []).map((s) =>
                          s.state === "now" ? { ...s, state: "ok" } : s,
                        ),
                      }
                    : null,
                  streamingReply: {
                    streamKey,
                    id: streamKey,
                    text: accumulatedText,
                    done: false,
                  },
                  messagesBySession: {
                    ...state.messagesBySession,
                    [activeSessionId]: nextList,
                  },
                };
              });
            },
          });

          set((state) => {
            const currentList = state.messagesBySession[activeSessionId] || [];
            const finalAssistant = { ...result.assistantMessage, streaming: false };
            const withUserReplaced = currentList.map((message) => {
              if (message.id === optimisticUserMessage.id) {
                return { ...result.userMessage, status: "sent" };
              }
              if (message.id === streamKey) {
                return finalAssistant;
              }
              return message;
            });
            const finalMessages = streamInserted
              ? withUserReplaced
              : [...withUserReplaced, finalAssistant];

            const finalActDone = get().liveActivity;
            const finalizedSteps = (finalActDone?.steps || []).map((s) =>
              s.state === "now" || s.state === "pending" ? { ...s, state: "ok" } : s,
            );
            const hasStepError = finalizedSteps.some((s) => s.state === "bad");
            if (finalActDone) {
              liveActivityClearTimer = setTimeout(() => {
                const cur = get().liveActivity;
                if (cur?.phase === "complete" || cur?.phase === "error") {
                  set({ liveActivity: null });
                }
              }, hasStepError ? 3600 : 2800);
            }

            return {
              isSending: false,
              typingSessionId: null,
              connectionLabel: "API online",
              liveActivity: finalActDone
                ? {
                    ...finalActDone,
                    phase: hasStepError ? "error" : "complete",
                    form: "sphere",
                    label: hasStepError
                      ? "Action could not complete"
                      : finalActDone.label === "Composing reply"
                        ? "Completed"
                        : finalActDone.label,
                    glyph: hasStepError
                      ? "excl"
                      : (result.assistantMessage?.toolResults || []).length > 0
                        ? "check"
                        : finalActDone.glyph,
                    doneAt: Date.now(),
                    steps: finalizedSteps,
                  }
                : null,
              streamingReply: {
                streamKey,
                id: finalAssistant.id,
                text: finalAssistant.content,
                done: true,
              },
              latestLiveReply: {
                id: finalAssistant.id,
                content: finalAssistant.content,
                streamedViaId: streamInserted ? streamKey : null,
              },
              sessions: state.sessions.map((session) =>
                session.id === activeSessionId
                  ? {
                      ...session,
                      conversationId: result.conversation.id,
                      title: session.title === "New Session" ? result.conversation.title : session.title,
                      updatedAt: result.conversation.updatedAt || new Date().toISOString(),
                    }
                  : session,
              ),
              remoteConversations: [
                result.conversation,
                ...state.remoteConversations.filter((item) => item.id !== result.conversation.id),
              ],
              messagesBySession: {
                ...state.messagesBySession,
                [activeSessionId]: finalMessages,
              },
            };
          });
        } catch (error) {
          set((state) => ({
            isSending: false,
            typingSessionId: null,
            liveActivity: state.liveActivity
              ? {
                  ...state.liveActivity,
                  phase: "error",
                  form: "sphere",
                  glyph: "excl",
                  label: "Command interrupted",
                  doneAt: Date.now(),
                }
              : null,
            streamingReply: null,
            error: error.message,
            connectionLabel: error.message?.includes("locked") ? "Locked" : "Offline mode",
            messagesBySession: {
              ...state.messagesBySession,
              [activeSessionId]: (state.messagesBySession[activeSessionId] || [])
                .filter((message) => message.id !== streamKey)
                .map((message) =>
                  message.id === optimisticUserMessage.id
                    ? { ...message, status: "failed" }
                    : message,
                ),
            },
          }));
        }
      },

      receiveProactiveEvent: (event) => {
        if (!event?.id || !event?.message) return;
        const { activeSessionId } = get();
        const messageId = `proactive-${event.id}`;
        set((state) => {
          const list = state.messagesBySession[activeSessionId] || [];
          if (list.some((item) => item.id === messageId)) return state;
          const cardText = event.title ? `${event.title}\n${event.message}` : event.message;
          return {
            messagesBySession: {
              ...state.messagesBySession,
              [activeSessionId]: [
                ...list,
                {
                  id: messageId,
                  role: "assistant",
                  content: cardText,
                  createdAt: new Date().toISOString(),
                  status: "sent",
                  source: "proactive",
                  metadata: {
                    proactive_kind: event.kind,
                    proactive_id: event.id,
                  },
                  toolResults: [],
                  retrievedMemories: [],
                },
              ],
            },
          };
        });
      },

      retryMessage: async (messageId) => {
        const { activeSessionId, messagesBySession } = get();
        const list = messagesBySession[activeSessionId] || [];
        const failedMessage = list.find((item) => item.id === messageId);
        if (!failedMessage) return;

        set((state) => ({
          messagesBySession: {
            ...state.messagesBySession,
            [activeSessionId]: state.messagesBySession[activeSessionId].filter((item) => item.id !== messageId),
          },
        }));

        await get().sendCurrentMessage(failedMessage.content);
      },

      clearError: () => set({ error: null }),
      dismissActivity: () => set({ liveActivity: null }),
    }),
    {
      name: "vortex-desktop-store",
      storage: createJSONStorage(() => window.localStorage),
      partialize: (state) => ({
        sessions: state.sessions,
        messagesBySession: state.messagesBySession,
      }),
      onRehydrateStorage: () => (state) => {
        if (!state) return;
        const existingMap = new Map((state.sessions || []).map((s) => [s.id, s]));
        const ensured = [];
        for (const def of DEFAULT_SESSIONS) {
          const prev = existingMap.get(def.id);
          ensured.push(
            createSessionPayload({
              ...def,
              ...(prev || {}),
              pinned: true,
            }),
          );
          existingMap.delete(def.id);
        }
        for (const extra of existingMap.values()) {
          ensured.push(extra);
        }
        state.sessions = ensured;
        state.activeSessionId = "general";
        state.latestLiveReply = null;
        state.streamingReply = null;
        state.liveActivity = null;
      },
    },
  ),
);
