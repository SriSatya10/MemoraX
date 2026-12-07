import axios, { type AxiosError } from "axios";

const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

export const API_BASE_URL: string =
  import.meta.env.VITE_API_BASE_URL?.trim() || DEFAULT_API_BASE_URL;

export interface ApiErrorDetail {
  detail?: unknown;
  message?: string;
}

export class ApiError extends Error {
  public readonly status: number | null;
  public readonly code: string;
  public readonly detail: unknown;

  constructor(
    message: string,
    status: number | null = null,
    code = "API_ERROR",
    detail: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export function normalizeApiError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error;
  }

  if (axios.isAxiosError(error)) {
    const axiosErr = error as AxiosError<ApiErrorDetail>;
    const status = axiosErr.response?.status ?? null;
    const data = axiosErr.response?.data;

    let message = axiosErr.message || "Request failed";
    if (data && typeof data === "object") {
      if (typeof data.detail === "string") {
        message = data.detail;
      } else if (typeof data.message === "string") {
        message = data.message;
      } else if (data.detail !== undefined) {
        message = JSON.stringify(data.detail);
      }
    }

    const code =
      status !== null
        ? `HTTP_${status}`
        : axiosErr.code || "NETWORK_ERROR";

    return new ApiError(message, status, code, data?.detail ?? data ?? null);
  }

  if (error instanceof Error) {
    return new ApiError(error.message, null, "UNEXPECTED_ERROR", null);
  }

  return new ApiError("An unknown API error occurred.", null, "UNKNOWN_ERROR", error);
}

const AUTH_TOKEN_STORAGE_KEY = "memorax_auth_token";
export const AUTH_EXPIRED_EVENT = "memorax:auth-expired";

export function getStoredAuthToken(): string | null {
  try {
    return window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredAuthToken(token: string): void {
  try {
    window.localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, token);
  } catch {
    // Ignore storage quota / privacy mode errors
  }
}

export function clearStoredAuthToken(): void {
  try {
    window.localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 15000,
  headers: {
    "Content-Type": "application/json",
    Accept: "application/json",
  },
});

apiClient.interceptors.request.use((config) => {
  const token = getStoredAuthToken();
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    const normalized = normalizeApiError(error);
    if (normalized.status === 401) {
      const reqUrl = axios.isAxiosError(error) ? error.config?.url ?? "" : "";
      if (!reqUrl.includes("/auth/google")) {
        clearStoredAuthToken();
        window.dispatchEvent(new CustomEvent(AUTH_EXPIRED_EVENT));
      }
    }
    return Promise.reject(normalized);
  },
);

