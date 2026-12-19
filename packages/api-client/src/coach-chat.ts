import type {
  CoachAiChatMessage,
  CoachAiChatMessageCreatePayload,
  CoachAiChatSendResponse,
  CoachAiChatThread,
  CoachAiChatThreadCreatePayload,
} from "@sport-app/shared";

import { authenticatedFetchOk } from "./auth";

const COACH_CHAT_TIMEOUT_MS = 90_000;

export async function fetchCoachAiChatThreads(): Promise<CoachAiChatThread[]> {
  const res = await authenticatedFetchOk("/coach/chat/threads");
  return res.json() as Promise<CoachAiChatThread[]>;
}

export async function createCoachAiChatThread(
  payload: CoachAiChatThreadCreatePayload = {},
): Promise<CoachAiChatThread> {
  const res = await authenticatedFetchOk("/coach/chat/threads", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.json() as Promise<CoachAiChatThread>;
}

export async function fetchCoachAiChatMessages(threadId: string): Promise<CoachAiChatMessage[]> {
  const res = await authenticatedFetchOk(`/coach/chat/threads/${threadId}/messages`);
  return res.json() as Promise<CoachAiChatMessage[]>;
}

export async function sendCoachAiChatMessage(
  threadId: string,
  payload: CoachAiChatMessageCreatePayload,
): Promise<CoachAiChatSendResponse> {
  const res = await authenticatedFetchOk(`/coach/chat/threads/${threadId}/messages`, {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: COACH_CHAT_TIMEOUT_MS,
  });
  return res.json() as Promise<CoachAiChatSendResponse>;
}
