import { apiClient } from "./client";
import type {
  AuthConfigResponse,
  AuthMeResponse,
  AuthSessionResponse,
  BitemporalQueryRequest,
  BitemporalQueryResponse,
  ClaimExtractionRequest,
  ClaimExtractionResponse,
  DemoResetResponse,
  DemoSeedRequest,
  DemoSeedResponse,
  EventDetailResponse,
  HealthResponse,
  IngestClaimRequest,
  IngestResponse,
  ListEventsParams,
  ListMemoriesParams,
  MemoryDependenciesResponse,
  MemoryEventRecord,
  MemoryLineageResponse,
  MemoryRecord,
  MemoryTimelineResponse,
  QuarantineItem,
  QuarantineReviewRequest,
  QuarantineReviewResponse,
  PythonDemoSeedResponse,
  RetrieveRequest,
  RetrieveResponse,
  RollbackPayload,
  RollbackResponse,
} from "./types";

export async function checkHealth(): Promise<HealthResponse> {
  const { data } = await apiClient.get<HealthResponse>("/health");
  return data;
}

export async function extractClaims(
  payload: ClaimExtractionRequest,
): Promise<ClaimExtractionResponse> {
  const { data } = await apiClient.post<ClaimExtractionResponse>(
    "/claims/extract",
    payload,
  );
  return data;
}

export async function ingestClaim(
  payload: IngestClaimRequest,
): Promise<IngestResponse> {
  const { data } = await apiClient.post<IngestResponse>(
    "/claims/ingest",
    payload,
  );
  return data;
}

export async function simulateClaimImpact(
  payload: IngestClaimRequest,
): Promise<IngestResponse> {
  const { data } = await apiClient.post<IngestResponse>(
    "/claims/simulate",
    payload,
  );
  return data;
}

export async function listMemories(
  params?: ListMemoriesParams,
): Promise<MemoryRecord[]> {
  const { data } = await apiClient.get<MemoryRecord[]>("/memories", { params });
  return data;
}

export async function queryTemporalMemories(
  payload: BitemporalQueryRequest,
): Promise<BitemporalQueryResponse> {
  const { data } = await apiClient.post<BitemporalQueryResponse>(
    "/memories/query-temporal",
    payload,
  );
  return data;
}

export async function getMemoryLineage(
  lineageId: string,
): Promise<MemoryLineageResponse> {
  const { data } = await apiClient.get<MemoryLineageResponse>(
    `/memories/${encodeURIComponent(lineageId)}`,
  );
  return data;
}

export async function getMemoryTimeline(
  lineageId: string,
): Promise<MemoryTimelineResponse> {
  const { data } = await apiClient.get<MemoryTimelineResponse>(
    `/memories/${encodeURIComponent(lineageId)}/timeline`,
  );
  return data;
}

export async function getMemoryDependencies(
  lineageId: string,
): Promise<MemoryDependenciesResponse> {
  const { data } = await apiClient.get<MemoryDependenciesResponse>(
    `/memories/${encodeURIComponent(lineageId)}/dependencies`,
  );
  return data;
}

export async function listEvents(
  params?: ListEventsParams,
): Promise<MemoryEventRecord[]> {
  const { data } = await apiClient.get<MemoryEventRecord[]>("/events", {
    params,
  });
  return data;
}

export async function getEventDetail(
  eventId: string,
): Promise<EventDetailResponse> {
  const { data } = await apiClient.get<EventDetailResponse>(
    `/events/${encodeURIComponent(eventId)}`,
  );
  return data;
}

export async function rollbackEvent(
  eventId: string,
  payload: RollbackPayload,
): Promise<RollbackResponse> {
  const { data } = await apiClient.post<RollbackResponse>(
    `/events/${encodeURIComponent(eventId)}/rollback`,
    payload,
  );
  return data;
}

export async function listQuarantine(): Promise<QuarantineItem[]> {
  const { data } = await apiClient.get<QuarantineItem[]>("/quarantine");
  return data;
}

export async function reviewQuarantineEvidence(
  evidenceId: string,
  payload: QuarantineReviewRequest,
): Promise<QuarantineReviewResponse> {
  const { data } = await apiClient.post<QuarantineReviewResponse>(
    `/quarantine/${encodeURIComponent(evidenceId)}/review`,
    payload,
  );
  return data;
}

export async function seedNovapayDemo(
  payload: DemoSeedRequest = { max_step: 6 },
): Promise<DemoSeedResponse> {
  const { data } = await apiClient.post<DemoSeedResponse>(
    "/demo/novapay/seed",
    payload,
  );
  return data;
}

export async function seedPythonDemo(): Promise<PythonDemoSeedResponse> {
  const { data } = await apiClient.post<PythonDemoSeedResponse>("/demo/python/seed");
  return data;
}

export async function retrieveMemories(
  payload: RetrieveRequest,
): Promise<RetrieveResponse> {
  const { data } = await apiClient.post<RetrieveResponse>("/retrieve", payload);
  return data;
}

export async function resetDemoWorkspace(): Promise<DemoResetResponse> {
  const { data } = await apiClient.post<DemoResetResponse>("/demo/reset");
  return data;
}

export async function getAuthConfig(): Promise<AuthConfigResponse> {
  const { data } = await apiClient.get<AuthConfigResponse>("/auth/config");
  return data;
}

export async function loginWithGoogle(
  credential: string,
): Promise<AuthSessionResponse> {
  const { data } = await apiClient.post<AuthSessionResponse>("/auth/google", {
    credential,
  });
  return data;
}

export async function getCurrentUser(): Promise<AuthMeResponse> {
  const { data } = await apiClient.get<AuthMeResponse>("/auth/me");
  return data;
}

export async function logoutAuth(): Promise<void> {
  try {
    await apiClient.post("/auth/logout");
  } catch {
    // Stateless JWT logout; clear local token regardless
  }
}

