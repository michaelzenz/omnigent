import type { ComponentPropsWithoutRef, ReactNode } from "react";
import { MessageResponse } from "@/components/ai-elements/message";
import { sameServerSessionPath } from "@/components/ai-elements/streamdown-security";
import {
  MENTION_PILL_CLASS,
  SessionMentionPill,
  SessionPillContent,
  STREAMDOWN_LINK_CLASS,
} from "@/components/blocks/ChatMarkdown";
import { stripBasePath, withBasePath } from "@/lib/basePath";
import { cn } from "@/lib/utils";
import { useGlobalHubChat } from "./GlobalHubChat";

const SESSION_PATH = /^\/c\/([A-Za-z0-9_-]+)\/?$/;

/**
 * The id of the session a link opens on the server ``page`` is served from,
 * or ``null`` for any other link.
 */
export function boardSessionId(
  href: string,
  page: { href: string; origin: string; protocol: string; host: string },
): string | null {
  let path = sameServerSessionPath(href, page);
  if (!path) {
    let url: URL;
    try {
      url = new URL(href, page.href);
    } catch {
      return null;
    }
    if (url.origin !== page.origin) return null;
    path = stripBasePath(url.pathname);
  }
  return SESSION_PATH.exec(path)?.[1] ?? null;
}

function textOf(children: ReactNode): string {
  if (typeof children === "string" || typeof children === "number") return String(children);
  return Array.isArray(children) ? children.map(textOf).join("") : "";
}

/**
 * A session pill that opens the session in the board's chat panel, like a chat
 * button. A click with a modifier key opens the session's page instead.
 */
function ChatSessionPill({ id, children }: { id: string; children: ReactNode }) {
  const chat = useGlobalHubChat();
  return (
    <a
      href={withBasePath(`/c/${encodeURIComponent(id)}`)}
      data-testid="mention-pill"
      data-globalhub-chat-opener=""
      data-keeps-update-flag=""
      className={MENTION_PILL_CLASS}
      title="Open the chat"
      onClick={(event) => {
        if (
          event.button !== 0 ||
          event.metaKey ||
          event.ctrlKey ||
          event.shiftKey ||
          event.altKey
        ) {
          return;
        }
        event.preventDefault();
        chat.toggle({ sessionId: id, title: textOf(children) || "Session", kind: "Session" });
      }}
    >
      <SessionPillContent isSubagent={false}>{children}</SessionPillContent>
    </a>
  );
}

/**
 * A markdown link: a session on this server is a pill that opens it in the app,
 * or in the board's chat panel when ``opensChat`` is set.
 */
function BoardMarkdownLink({
  href,
  className,
  children,
  node: _node,
  target: _target,
  rel: _rel,
  opensChat = false,
  ...props
}: ComponentPropsWithoutRef<"a"> & { node?: unknown; opensChat?: boolean }) {
  const sessionId =
    typeof href === "string" && typeof window !== "undefined"
      ? boardSessionId(href, window.location)
      : null;
  if (sessionId && opensChat) {
    return <ChatSessionPill id={sessionId}>{children}</ChatSessionPill>;
  }
  if (sessionId) {
    return (
      <SessionMentionPill id={sessionId} isSubagent={false}>
        {children}
      </SessionMentionPill>
    );
  }
  return (
    <a
      href={href}
      className={cn(STREAMDOWN_LINK_CLASS, className)}
      data-streamdown="link"
      target="_blank"
      rel="noreferrer"
      {...props}
    >
      {children}
    </a>
  );
}

function BoardMarkdownChatLink(props: ComponentPropsWithoutRef<"a"> & { node?: unknown }) {
  return <BoardMarkdownLink {...props} opensChat />;
}

const BOARD_MARKDOWN_COMPONENTS = { a: BoardMarkdownLink };
const BOARD_MARKDOWN_CHAT_COMPONENTS = { a: BoardMarkdownChatLink };

/**
 * Markdown that the board's agents write, such as a task overview or a system notice.
 *
 * @param openSessionsInChat - Open a link to a session in the board's chat panel
 *   instead of on the session's page.
 */
export function BoardMarkdown({
  children,
  openSessionsInChat = false,
}: {
  children: string;
  openSessionsInChat?: boolean;
}) {
  return (
    <MessageResponse
      allowGitHubAttachmentImages
      components={openSessionsInChat ? BOARD_MARKDOWN_CHAT_COMPONENTS : BOARD_MARKDOWN_COMPONENTS}
    >
      {children}
    </MessageResponse>
  );
}
