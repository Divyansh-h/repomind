import type {
  ChatRequestPayload,
  ChatResponseData,
  ChatStreamEvent,
} from "../types/repomind";

const RAW_API_BASE_URL = import.meta.env.VITE_API_BASE_URL as string | undefined;
const API_BASE_URL =
  RAW_API_BASE_URL !== undefined
    ? RAW_API_BASE_URL.replace(/\/+$/, "")
    : "http://localhost:8000";

interface APIEnvelope<T> {
  success: boolean;
  message?: string;
  data?: T;
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
}

/**
 * Submits a repository question to FastAPI `POST /api/chat` (non-streaming).
 * Returns `null` only when the backend server is unreachable (network/timeout error).
 */
export async function queryRepositoryAgent(
  payload: ChatRequestPayload
): Promise<ChatResponseData | null> {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), 30000);

  try {
    const response = await fetch(`${API_BASE_URL}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });

    const envelope = (await response.json().catch(() => null)) as
      | APIEnvelope<ChatResponseData>
      | null;

    if (!response.ok || !envelope?.success || !envelope.data) {
      throw new Error(
        envelope?.error?.message ||
          envelope?.message ||
          `Chat request failed with status ${response.status}.`
      );
    }

    return envelope.data;
  } catch (err) {
    if (
      err instanceof TypeError ||
      (err instanceof DOMException && err.name === "AbortError")
    ) {
      return null;
    }
    throw err;
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export interface StreamChatHandlers {
  signal?: AbortSignal;
  onStatus?: (stage: string, message: string) => void;
  onDelta?: (content: string) => void;
  onDone?: (event: Extract<ChatStreamEvent, { type: "done" }>) => void;
  onError?: (code: string, message: string) => void;
}

export interface StreamResult {
  connected: boolean;
  completed: boolean;
  aborted: boolean;
}

/**
 * Streams LangGraph chat responses from FastAPI `POST /api/chat/stream`
 * using `fetch` + `ReadableStream`.
 */
export async function streamRepositoryAgent(
  payload: ChatRequestPayload,
  handlers: StreamChatHandlers
): Promise<StreamResult> {
  let response: Response;

  try {
    response = await fetch(`${API_BASE_URL}/api/chat/stream`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(payload),
      signal: handlers.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      return { connected: true, completed: false, aborted: true };
    }
    if (err instanceof TypeError) {
      return { connected: false, completed: false, aborted: false };
    }
    throw err;
  }

  if (!response.ok) {
    const errPayload = (await response.json().catch(() => null)) as
      | APIEnvelope<unknown>
      | null;
    throw new Error(
      errPayload?.error?.message ||
        errPayload?.message ||
        `Streaming chat request failed with status ${response.status}.`
    );
  }

  if (!response.body) {
    throw new Error("Streaming response body is unavailable in this browser.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let receivedDone = false;

  const processFrame = (frame: string) => {
    const lines = frame.split("\n");
    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line.startsWith("data:")) continue;
      const jsonStr = line.slice(5).trim();
      if (!jsonStr) continue;

      const event = JSON.parse(jsonStr) as ChatStreamEvent;
      if (event.type === "status") {
        handlers.onStatus?.(event.stage, event.message);
      } else if (event.type === "delta") {
        handlers.onDelta?.(event.content);
      } else if (event.type === "done") {
        receivedDone = true;
        handlers.onDone?.(event);
      } else if (event.type === "error") {
        handlers.onError?.(event.code, event.message);
      }
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split("\n\n");
      buffer = frames.pop() ?? "";

      for (const frame of frames) {
        if (frame.trim()) {
          processFrame(frame);
        }
      }
    }

    if (buffer.trim()) {
      processFrame(buffer);
    }

    return { connected: true, completed: receivedDone, aborted: false };
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      return { connected: true, completed: false, aborted: true };
    }
    throw err;
  } finally {
    reader.releaseLock();
  }
}
