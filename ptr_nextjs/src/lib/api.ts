export type ApiMethod = "GET" | "POST" | "PATCH" | "DELETE";

type ApiOptions = {
  method?: ApiMethod;
  body?: unknown;
  headers?: Record<string, string>;
  timeout?: number;
};

type ErrorEnvelope = {
  error?: { code?: string; message?: string; fields?: Record<string, string | string[]> };
  detail?: string;
  url?: string[];
};

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code = "UNKNOWN_ERROR",
    public details?: ErrorEnvelope,
  ) {
    super(message);
  }
}

let csrfToken: string | null = null;
let csrfRequest: Promise<string> | null = null;

export async function prepareCsrf(force = false) {
  if (csrfToken && !force) return csrfToken;
  if (csrfRequest) return csrfRequest;
  csrfRequest = (async () => {
    const response = await fetch("/api/auth/csrf/", {
      credentials: "same-origin",
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
    if (!response.ok) throw new ApiError("보안 연결을 준비하지 못했어요.", response.status);
    const data = (await response.json()) as { csrf_token: string };
    csrfToken = data.csrf_token;
    return data.csrf_token;
  })().finally(() => { csrfRequest = null; });
  return csrfRequest;
}

function errorMessage(status: number, data: ErrorEnvelope | null) {
  if (data?.error?.message) return data.error.message;
  if (status === 429) return "요청이 많아요. 잠시 후 다시 시도해주세요.";
  if (status >= 500) return "요청을 처리하지 못했어요. 잠시 후 다시 시도해주세요.";
  if (status === 404) return "요청한 정보를 찾을 수 없어요.";
  if (status === 401) return "카카오 로그인이 필요해요.";
  if (status === 400 && Array.isArray(data?.url)) {
    return "공개된 제품 주소를 확인해주세요. 예: https://example.com";
  }
  return "요청을 처리하지 못했어요. 잠시 후 다시 시도해주세요.";
}

export async function api<T>(path: string, options?: ApiOptions | unknown): Promise<T> {
  const normalized: ApiOptions =
    options && typeof options === "object" &&
    ("method" in options || "body" in options || "headers" in options || "timeout" in options)
      ? (options as ApiOptions)
      : options === undefined
        ? {}
        : { method: "POST", body: options };
  const method = normalized.method ?? (normalized.body === undefined ? "GET" : "POST");
  const unsafe = method !== "GET";
  let response: Response;
  try {
    const token = unsafe ? await prepareCsrf() : null;
    response = await fetch(`/api/${path}`, {
      method,
      credentials: "same-origin",
      headers: {
        ...(normalized.body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(token ? { "X-CSRFToken": token } : {}),
        ...normalized.headers,
      },
      body: normalized.body === undefined ? undefined : JSON.stringify(normalized.body),
      cache: "no-store",
      signal: AbortSignal.timeout(normalized.timeout ?? 15_000),
    });
  } catch {
    throw new ApiError("연결하지 못했어요. 잠시 후 다시 시도해주세요.", 0, "NETWORK_ERROR");
  }
  if (response.status === 204) return undefined as T;
  const data = (await response.json().catch(() => null)) as ErrorEnvelope | T | null;
  if (!response.ok) {
    const envelope = data as ErrorEnvelope | null;
    throw new ApiError(
      errorMessage(response.status, envelope),
      response.status,
      envelope?.error?.code ?? "UNKNOWN_ERROR",
      envelope ?? undefined,
    );
  }
  return data as T;
}
