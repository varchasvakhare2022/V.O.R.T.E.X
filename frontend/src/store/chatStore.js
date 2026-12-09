import { create } from "zustand";
import { persist, createJSONStorage } from "zustand/middleware";
import {
  createConversation as createConversationRequest,
  deleteRemoteConversation,
  fetchConversations,
  fetchMessages,
  sendMessage,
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
          const remote = await fetchConversations();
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
              connectionLabel: "API online",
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

        set((state) => ({
          isSending: true,
          typingSessionId: activeSessionId,
          error: null,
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

          const result = await sendMessage({
            conversationId,
            content,
            sessionId: activeSession.id,
            mode: activeSession.id,
            userId: "local-user",
            memoryEnabled: true,
            memoryScope: "global",
          });

          set((state) => {
            const updatedMessages = (state.messagesBySession[activeSessionId] || []).map((message) =>
              message.id === optimisticUserMessage.id
                ? { ...result.userMessage, status: "sent" }
                : message,
            );

            return {
              isSending: false,
              typingSessionId: null,
              connectionLabel: "API online",
              latestLiveReply: {
                id: result.assistantMessage.id,
                content: result.assistantMessage.content,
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
                [activeSessionId]: [...updatedMessages, result.assistantMessage],
              },
            };
          });
        } catch (error) {
          set((state) => ({
            isSending: false,
            typingSessionId: null,
            error: error.message,
            connectionLabel: error.message?.includes("locked") ? "Locked" : "Offline mode",
            messagesBySession: {
              ...state.messagesBySession,
              [activeSessionId]: (state.messagesBySession[activeSessionId] || []).map((message) =>
                message.id === optimisticUserMessage.id
                  ? { ...message, status: "failed" }
                  : message,
              ),
            },
          }));
        }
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
      },
    },
  ),
);
