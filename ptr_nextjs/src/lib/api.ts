export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export async function api<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(15000),
    });
  } catch {
    throw new ApiError("서버에 연결하지 못했어요. 잠시 후 다시 시도해주세요.", 0);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const message = response.status === 429 ? "요청이 많아요. 잠시 후 다시 시도해주세요."
      : typeof data?.detail === "string" ? data.detail
      : data?.url?.[0] || "요청을 처리하지 못했어요. 잠시 후 다시 시도해주세요.";
    throw new ApiError(message, response.status);
  }
  return data;
}
