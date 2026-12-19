import type {
  ActivityTypesList,
  AthleteWeightDynamics,
  CoachAthleteActiveCreditBatch,
  CoachAthleteSessionHistoryEntry,
  CoachAthleteSessionsResponse,
  CoachAthleteSummary,
  CoachAthleteWeightMeasurementResponse,
  CoachGuidedAssignPayload,
  CoachGuidedScheduleActivity,
  CoachGuidedWorkoutListItem,
  CustomWorkout,
  CustomWorkoutDraft,
  CustomWorkoutUpsertPayload,
  GuidedDraftChatMessage,
  GuidedDraftChatResponse,
  GuidedWorkout,
  GuidedWorkoutDraft,
  UserResponse,
} from "@sport-app/shared";

import { authenticatedFetchOk } from "./auth";

export async function fetchCoachAthletes(): Promise<CoachAthleteSummary[]> {
  const res = await authenticatedFetchOk("/coach/athletes");
  return res.json() as Promise<CoachAthleteSummary[]>;
}

export async function fetchCoachActivityTypes(): Promise<ActivityTypesList> {
  const res = await authenticatedFetchOk("/coach/activity-types");
  return res.json() as Promise<ActivityTypesList>;
}

export async function fetchCoachCustomWorkouts(): Promise<CustomWorkout[]> {
  const res = await authenticatedFetchOk("/coach/custom-workouts");
  return res.json() as Promise<CustomWorkout[]>;
}

export async function draftCoachCustomWorkoutFromText(text: string): Promise<CustomWorkoutDraft> {
  const res = await authenticatedFetchOk("/coach/custom-workouts/draft-from-text", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
  return res.json() as Promise<CustomWorkoutDraft>;
}

export async function createCoachCustomWorkout(payload: CustomWorkoutUpsertPayload): Promise<CustomWorkout> {
  const res = await authenticatedFetchOk("/coach/custom-workouts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.json() as Promise<CustomWorkout>;
}

export async function updateCoachCustomWorkout(
  workoutId: string,
  payload: CustomWorkoutUpsertPayload,
): Promise<CustomWorkout> {
  const res = await authenticatedFetchOk(`/coach/custom-workouts/${workoutId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
  return res.json() as Promise<CustomWorkout>;
}

export async function deleteCoachCustomWorkout(workoutId: string): Promise<void> {
  await authenticatedFetchOk(`/coach/custom-workouts/${workoutId}`, { method: "DELETE" });
}

/** Two model calls can run if the first JSON fails the check. */
const GUIDED_DRAFT_TIMEOUT_MS = 200_000;

export async function fetchCoachGuidedWorkouts(): Promise<CoachGuidedWorkoutListItem[]> {
  const res = await authenticatedFetchOk("/coach/guided-workouts");
  return res.json() as Promise<CoachGuidedWorkoutListItem[]>;
}

export async function draftCoachGuidedWorkoutFromText(
  text: string,
  title?: string,
): Promise<GuidedWorkoutDraft> {
  const res = await authenticatedFetchOk("/coach/guided-workouts/draft-from-text", {
    method: "POST",
    body: JSON.stringify({ text, title: title?.trim() || null }),
    timeoutMs: GUIDED_DRAFT_TIMEOUT_MS,
  });
  return res.json() as Promise<GuidedWorkoutDraft>;
}

export async function draftCoachGuidedWorkoutChat(
  messages: GuidedDraftChatMessage[],
  title?: string,
): Promise<GuidedDraftChatResponse> {
  const res = await authenticatedFetchOk("/coach/guided-workouts/draft-chat", {
    method: "POST",
    body: JSON.stringify({ messages, title: title?.trim() || null }),
    timeoutMs: GUIDED_DRAFT_TIMEOUT_MS,
  });
  return res.json() as Promise<GuidedDraftChatResponse>;
}

export async function fetchCoachGuidedActivities(
  athleteId: string,
): Promise<CoachGuidedScheduleActivity[]> {
  const res = await authenticatedFetchOk(`/coach/athletes/${athleteId}/guided-activities`);
  return res.json() as Promise<CoachGuidedScheduleActivity[]>;
}

export async function assignCoachGuidedWorkout(
  payload: CoachGuidedAssignPayload,
): Promise<GuidedWorkout> {
  const res = await authenticatedFetchOk("/coach/guided-workouts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.json() as Promise<GuidedWorkout>;
}

export async function deleteCoachGuidedWorkout(workoutId: string): Promise<void> {
  await authenticatedFetchOk(`/coach/guided-workouts/${workoutId}`, { method: "DELETE" });
}

export async function createManagedAthlete(payload: { display_name: string }): Promise<CoachAthleteSummary> {
  const res = await authenticatedFetchOk("/coach/athletes", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return res.json() as Promise<CoachAthleteSummary>;
}

export async function uploadCoachAvatar(file: Blob): Promise<UserResponse> {
  const formData = new FormData();
  formData.append("file", file, "avatar.jpg");
  const res = await authenticatedFetchOk("/coach/avatar", {
    method: "POST",
    body: formData,
  });
  return res.json() as Promise<UserResponse>;
}

export async function addCoachAthleteSessions(payload: {
  athlete_id: string;
  count: number;
}): Promise<CoachAthleteSessionsResponse> {
  const res = await authenticatedFetchOk(`/coach/athletes/${payload.athlete_id}/sessions/add`, {
    method: "POST",
    body: JSON.stringify({ count: payload.count }),
  });
  return res.json() as Promise<CoachAthleteSessionsResponse>;
}

export async function completeCoachAthleteSession(payload: {
  athlete_id: string;
}): Promise<CoachAthleteSessionsResponse> {
  const res = await authenticatedFetchOk(`/coach/athletes/${payload.athlete_id}/sessions/complete`, {
    method: "POST",
  });
  return res.json() as Promise<CoachAthleteSessionsResponse>;
}

export async function addCoachAthleteWeightMeasurement(payload: {
  athlete_id: string;
  weight_kg: number;
}): Promise<CoachAthleteWeightMeasurementResponse> {
  const res = await authenticatedFetchOk(`/coach/athletes/${payload.athlete_id}/weight/measurements`, {
    method: "POST",
    body: JSON.stringify({ weight_kg: payload.weight_kg }),
  });
  return res.json() as Promise<CoachAthleteWeightMeasurementResponse>;
}

export async function fetchCoachAthleteWeightDynamics(athleteId: string): Promise<AthleteWeightDynamics> {
  const res = await authenticatedFetchOk(`/coach/athletes/${athleteId}/weight/dynamics`);
  return res.json() as Promise<AthleteWeightDynamics>;
}

export async function fetchCoachAthleteSessionHistory(
  athleteId: string,
  year: number,
  month: number,
): Promise<CoachAthleteSessionHistoryEntry[]> {
  const params = new URLSearchParams({
    year: String(year),
    month: String(month),
  });
  const res = await authenticatedFetchOk(`/coach/athletes/${athleteId}/sessions/history?${params}`);
  return res.json() as Promise<CoachAthleteSessionHistoryEntry[]>;
}

export async function fetchCoachAthleteActiveCreditBatches(
  athleteId: string,
): Promise<CoachAthleteActiveCreditBatch[]> {
  const res = await authenticatedFetchOk(`/coach/athletes/${athleteId}/sessions/active-batches`);
  return res.json() as Promise<CoachAthleteActiveCreditBatch[]>;
}

export async function deleteCoachAthleteSessionEntry(payload: {
  athlete_id: string;
  entry_id: string;
}): Promise<CoachAthleteSessionsResponse> {
  const res = await authenticatedFetchOk(
    `/coach/athletes/${payload.athlete_id}/sessions/entries/${payload.entry_id}`,
    { method: "DELETE" },
  );
  return res.json() as Promise<CoachAthleteSessionsResponse>;
}
