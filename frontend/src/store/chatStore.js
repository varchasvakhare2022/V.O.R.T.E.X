import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import {
  createConversation as createConversationRequest,
  deleteRemoteConversation,
  fetchConversations,
  fetchHealthStatus,
  fetchMessages,
  sendMessageStream,
  teachByScreenClick,
} from "@/services/chatService";
import { slugTitle } from "@/lib/utils";

function randomId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

const COMPANION_SESSION = {
  id: "general",
  icon: "✦",
  title: "VORTEX Companion",
  description: "One continuous personal assistant conversation with shared desktop, voice, and memory context.",
  pinned: true,
  quickActions: ["Check battery & RAM", "Search the web for AI news"],
};

const DEFAULT_SESSIONS = [COMPANION_SESSION];

const DEFAULT_SUGGESTIONS = [
  "Explain a concept",
  "Debug code",
  "Summarize text",
  "Ask anything",
];

function buildStarterMessages(sessionTitle = "VORTEX Companion") {
  return [
    {
      id: randomId(),
      role: "assistant",
      content: `${sessionTitle} online. Ask anything, control your laptop, search the web, inspect files, or save memory — all in this single continuous space.`,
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
  const isTelemetryOrAudio = /\b(volume|mute|unmute|brightness|music|song|track|battery|ram|cpu|disk)\b/.test(low);
  const isAction = /\b(open|launch|close|click|press|type|scroll|window|screenshot|screen)\b/.test(low);
  const form = isSearch ? "search" : isTelemetryOrAudio ? "bars" : isAction ? "reticle" : "sphere";
  const kind = isSearch ? "web" : isTelemetryOrAudio || isAction ? "app" : "thought";
  const label = isSearch
    ? "Searching the web"
    : isTelemetryOrAudio
      ? "Modulating system & hardware"
      : isAction
        ? "Driving desktop pipeline"
        : "Thinking...";
  return {
    active: true,
    phase: isSearch || isTelemetryOrAudio || isAction ? "tool_start" : "thinking",
    form,
    kind,
    glyph: isSearch ? "bolt" : null,
    label,
    detail: q.slice(0, 120),
    steps:
      isSearch || isTelemetryOrAudio || isAction
        ? [{ index: 0, label, detail: q.slice(0, 90), state: "now" }]
        : [],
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
        state: ev.needs_learning ? "ok" : ev.success === false ? "bad" : "ok",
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
      sessions: [createSessionPayload({ ...COMPANION_SESSION, updatedAt: new Date().toISOString() })],
      activeSessionId: COMPANION_SESSION.id,
      messagesBySession: {
        [COMPANION_SESSION.id]: buildStarterMessages(COMPANION_SESSION.title),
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

          const primaryConv = get().sessions.find((s) => s.id === "general") || get().sessions[0];
          const resolvedConvId =
            primaryConv?.conversationId ||
            remote.find((r) => (r.mode || "general") === "general")?.id ||
            remote[0]?.id ||
            null;

          let fetchedMessages = null;
          const existingMsgs = get().messagesBySession.general || [];
          const hasOnlyStarter =
            existingMsgs.length === 0 || (existingMsgs.length === 1 && existingMsgs[0].role === "assistant");
          if (resolvedConvId && hasOnlyStarter) {
            try {
              const msgs = await fetchMessages(resolvedConvId);
              if (msgs.length > 0) {
                fetchedMessages = msgs;
              }
            } catch {
              // Keep local starter messages if remote history fetch fails
            }
          }

          set((state) => {
            const base = state.sessions.find((s) => s.id === "general") || state.sessions[0] || COMPANION_SESSION;
            const match = remote.find((r) => String(r.id) === String(resolvedConvId));
            const singleSession = createSessionPayload({
              ...COMPANION_SESSION,
              ...base,
              title: COMPANION_SESSION.title,
              pinned: true,
              conversationId: resolvedConvId,
              updatedAt: match?.updatedAt || base.updatedAt,
            });

            return {
              sessions: [singleSession],
              activeSessionId: "general",
              messagesBySession: fetchedMessages
                ? { general: fetchedMessages }
                : { general: state.messagesBySession.general || buildStarterMessages(COMPANION_SESSION.title) },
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

      selectSession: async () => {
        set({ activeSessionId: "general", error: null });
      },

      createSession: () => {
        set({ activeSessionId: "general", error: null });
      },

      deleteSession: async () => {
        set({ activeSessionId: "general" });
      },

      clearUnpinnedSessions: () => {
        set((state) => ({
          sessions: state.sessions.slice(0, 1),
          activeSessionId: "general",
        }));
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
            const resolvedTeachPending =
              finalAssistant.teachPending || finalAssistant.metadata?.teach_pending || null;
            const resolvedConfirmationPending =
              finalAssistant.confirmationPending || finalAssistant.metadata?.confirmation_pending || null;
            const hasStepError = !resolvedTeachPending && finalizedSteps.some((s) => s.state === "bad");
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
                    label: resolvedTeachPending
                      ? "Need your guidance to learn"
                      : hasStepError
                        ? "Action could not complete"
                        : finalActDone.label === "Composing reply"
                          ? "Completed"
                          : finalActDone.label,
                    glyph: hasStepError
                      ? "excl"
                      : resolvedTeachPending
                        ? "reticle"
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
                diagram: finalAssistant.metadata?.diagram || null,
                screenAnnotations: finalAssistant.metadata?.screen_annotations || [],
                teachPending: resolvedTeachPending,
                confirmationPending: resolvedConfirmationPending,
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

      recordCircleRegionTurn: ({ question = "", answer = "", confirmationPending = null }) => {
        const { activeSessionId } = get();
        const userMsg = {
          id: `snip-u-${Date.now()}`,
          role: "user",
          content: `[Circled screen region] ${question}`,
          createdAt: new Date().toISOString(),
          status: "sent",
          toolResults: [],
          retrievedMemories: [],
        };
        const assistantMsg = {
          id: `snip-a-${Date.now() + 1}`,
          role: "assistant",
          content: answer || "Processed circled region.",
          createdAt: new Date().toISOString(),
          status: "sent",
          source: "circle_to_ask",
          metadata: {
            reply_source: "circle_to_ask",
            confirmation_pending: confirmationPending || null,
          },
          confirmationPending: confirmationPending || null,
          toolResults: [],
          retrievedMemories: [],
        };
        set((state) => ({
          latestLiveReply: {
            id: assistantMsg.id,
            content: assistantMsg.content,
            streamedViaId: null,
            diagram: null,
            screenAnnotations: [],
            teachPending: null,
            confirmationPending: confirmationPending || null,
          },
          messagesBySession: {
            ...state.messagesBySession,
            [activeSessionId]: [...(state.messagesBySession[activeSessionId] || []), userMsg, assistantMsg],
          },
        }));
      },

      submitTeachScreenClick: async ({ x, y, goal = "", label = "", executeNow = true }) => {
        const { activeSessionId, sessions } = get();
        const currentSession = sessions.find((s) => s.id === activeSessionId);
        const res = await teachByScreenClick({
          x,
          y,
          goal,
          label,
          conversationId: currentSession?.conversationId || null,
          executeNow,
        });
        const nextAssistant =
          res.assistantMessage || {
            id: `teach-${Date.now()}`,
            role: "assistant",
            content: res.summary || "Learned the clicked screen target.",
            createdAt: new Date().toISOString(),
            status: "sent",
            source: "teach_click",
            metadata: {
              reply_source: "teach_click",
              learned_procedure: res.procedure?.id || null,
            },
            toolResults: [],
            retrievedMemories: [],
            teachPending: null,
          };
        set((state) => ({
          latestLiveReply: {
            id: nextAssistant.id,
            content: nextAssistant.content,
            streamedViaId: null,
            diagram: null,
            screenAnnotations: [],
            teachPending: null,
            confirmationPending: null,
          },
          messagesBySession: {
            ...state.messagesBySession,
            [activeSessionId]: [...(state.messagesBySession[activeSessionId] || []), nextAssistant],
          },
        }));
        return res;
      },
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
        const existingList = state.sessions || [];
        const generalPrev = existingList.find((s) => s.id === "general") || existingList[0];
        const msgsMap = state.messagesBySession || {};
        const preservedMessages =
          (Array.isArray(msgsMap.general) && msgsMap.general.length > 0 && msgsMap.general) ||
          buildStarterMessages(COMPANION_SESSION.title);

        state.sessions = [
          createSessionPayload({
            ...COMPANION_SESSION,
            ...(generalPrev || {}),
            id: "general",
            title: COMPANION_SESSION.title,
            pinned: true,
          }),
        ];
        state.messagesBySession = { general: preservedMessages };
        state.activeSessionId = "general";
        state.latestLiveReply = null;
        state.streamingReply = null;
        state.liveActivity = null;
      },
    },
  ),
);
