export interface CoachAiChatThread {
  id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
}

export interface CoachAiChatChoice {
  id: string;
  label: string;
  value: string;
}

export interface CoachAiChatMessage {
  id: string;
  role: "user" | "assistant" | string;
  content: string;
  created_at: string;
  choices?: CoachAiChatChoice[];
}

export interface CoachAiChatSendResponse {
  user_message: CoachAiChatMessage;
  assistant_message: CoachAiChatMessage;
}

export interface CoachAiChatThreadCreatePayload {
  title?: string | null;
}

export interface CoachAiChatMessageCreatePayload {
  content: string;
}
