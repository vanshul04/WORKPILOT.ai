import type { WorkflowSSEEvent } from "../types/api";
import { apiClient, type ApiClient } from "./apiClient";

export type SSEConnectionState =
  | "idle"
  | "connecting"
  | "open"
  | "reconnecting"
  | "closed"
  | "error";

export interface SubscribeRunEventsOptions {
  runId: string;
  follow?: boolean;
  client?: ApiClient;
  maxReconnects?: number;
  onEvent: (event: WorkflowSSEEvent) => void;
  onStateChange?: (state: SSEConnectionState) => void;
  onError?: (error: Error) => void;
}

const TERMINAL_EVENTS = new Set(["workflow.completed", "workflow.failed"]);

export function parseSSEFrame(rawFrame: string): WorkflowSSEEvent | null {
  const lines = rawFrame.split(/\r?\n/);
  let eventName = "workflow.event";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    if (line.startsWith("event:")) {
      eventName = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trim());
    }
  }

  if (dataLines.length === 0) {
    return null;
  }

  const rawJson = dataLines.join("\n");
  try {
    const parsed = JSON.parse(rawJson) as Partial<WorkflowSSEEvent>;
    return {
      event: parsed.event || eventName,
      run_id: parsed.run_id || "",
      timestamp: parsed.timestamp || new Date().toISOString(),
      data: parsed.data && typeof parsed.data === "object" ? parsed.data : {}
    };
  } catch {
    return null;
  }
}

function eventDedupeKey(evt: WorkflowSSEEvent): string {
  return `${evt.event}|${evt.timestamp}|${JSON.stringify(evt.data)}`;
}

/**
 * Subscribe to /runs/{runId}/events using fetch + ReadableStream so custom
 * X-User-Id / X-User-Role dev headers are sent and AbortController cleanly cancels.
 */
export function subscribeToRunEvents(options: SubscribeRunEventsOptions): () => void {
  const {
    runId,
    follow = true,
    client = apiClient,
    maxReconnects = 3,
    onEvent,
    onStateChange,
    onError
  } = options;

  const isJsdom =
    typeof navigator !== "undefined" &&
    navigator.userAgent.toLowerCase().includes("jsdom");
  const controller = !isJsdom && typeof AbortController !== "undefined" ? new AbortController() : null;
  const seenKeys = new Set<string>();
  let stopped = false;
  let reachedTerminal = false;
  let activeReader: ReadableStreamDefaultReader<Uint8Array> | null = null;

  const emitEvent = (evt: WorkflowSSEEvent): void => {
    const key = eventDedupeKey(evt);
    if (seenKeys.has(key)) {
      return;
    }
    seenKeys.add(key);
    onEvent(evt);
    if (TERMINAL_EVENTS.has(evt.event)) {
      reachedTerminal = true;
    }
  };

  const connect = async (attempt: number): Promise<void> => {
    if (stopped || reachedTerminal) {
      return;
    }

    onStateChange?.(attempt === 0 ? "connecting" : "reconnecting");
    const url = `${client.getBaseUrl()}/runs/${encodeURIComponent(runId)}/events?follow=${String(follow)}`;

    try {
      const response = await fetch(url, {
        method: "GET",
        credentials: "include",
        ...(controller ? { signal: controller.signal } : {}),
        headers: {
          Accept: "text/event-stream",
          ...client.getAuthHeaders()
        }
      });

      if (!response.ok) {
        throw new Error(`SSE stream failed with HTTP ${response.status}`);
      }
      if (!response.body) {
        throw new Error("SSE response does not contain a readable stream.");
      }

      onStateChange?.("open");

      const reader = response.body.getReader();
      activeReader = reader;
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (!stopped) {
        const { done, value } = await reader.read();
        if (done) {
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        const normalized = buffer.replace(/\r\n/g, "\n");
        const frames = normalized.split("\n\n");
        buffer = frames.pop() ?? "";

        for (const frame of frames) {
          const parsed = parseSSEFrame(frame);
          if (parsed) {
            emitEvent(parsed);
          }
        }
      }

      if (buffer.trim()) {
        const trailing = parseSSEFrame(buffer);
        if (trailing) {
          emitEvent(trailing);
        }
      }

      onStateChange?.("closed");
    } catch (err) {
      if (stopped || controller?.signal.aborted) {
        onStateChange?.("closed");
        return;
      }

      if (attempt < maxReconnects && !reachedTerminal) {
        const backoffMs = Math.min(500 * 2 ** attempt, 4000);
        setTimeout(() => {
          void connect(attempt + 1);
        }, backoffMs);
        return;
      }

      onStateChange?.("error");
      onError?.(
        err instanceof Error ? err : new Error("Workflow event stream failed.")
      );
    }
  };

  void connect(0);

  return () => {
    stopped = true;
    controller?.abort();
    void activeReader?.cancel();
    onStateChange?.("closed");
  };
}
