import { ApiError, prepareCsrf } from "@/lib/api";

export async function uploadForm<T>(path: string, form: FormData, headers: Record<string, string>) {
  const token = await prepareCsrf();
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRFToken": token, ...headers },
      body: form,
      cache: "no-store",
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    throw new ApiError("이미지를 업로드하지 못했어요.", 0, "NETWORK_ERROR");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const message = data?.error?.message ?? "이미지를 업로드하지 못했어요.";
    throw new ApiError(message, response.status, data?.error?.code, data);
  }
  return data as T;
}
