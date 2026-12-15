export const API_BASE_URL =
  import.meta.env?.VITE_API_URL || "http://localhost:8000";

const TOKEN_STORAGE_KEY = "syllabuspilot_token";

let unauthorizedHandler = null;

export class ApiError extends Error {
  constructor(message, { status = 0, code = null, detail = null } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

export function getStoredToken() {
  if (typeof localStorage === "undefined") return null;
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token) {
  if (typeof localStorage === "undefined") return;
  localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function clearStoredToken() {
  if (typeof localStorage === "undefined") return;
  localStorage.removeItem(TOKEN_STORAGE_KEY);
}

function parseApiError(data, fallbackMessage) {
  if (!data) {
    return { message: fallbackMessage, code: null, detail: null };
  }
  if (typeof data.detail === "string") {
    return { message: data.detail, code: null, detail: data.detail };
  }
  if (Array.isArray(data.detail) && data.detail.length > 0) {
    const message = data.detail
      .map((item) => item?.msg || "Invalid input.")
      .join(" ");
    return { message, code: "VALIDATION_ERROR", detail: data.detail };
  }
  if (data.detail && typeof data.detail === "object") {
    return {
      message:
        typeof data.detail.message === "string" && data.detail.message.trim()
          ? data.detail.message
          : fallbackMessage,
      code:
        typeof data.detail.code === "string" ? data.detail.code : null,
      detail: data.detail,
    };
  }
  return { message: fallbackMessage, code: null, detail: data.detail ?? null };
}

export async function apiRequest(path, options = {}) {
  const {
    method = "GET",
    body = undefined,
    signal = undefined,
    skipUnauthorizedHandler = false,
  } = options;

  const headers = {};
  const token = getStoredToken();

  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  let requestBody = body;
  if (body !== undefined && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    requestBody = JSON.stringify(body);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: requestBody,
    signal,
  });

  const contentType = response.headers.get("content-type") || "";
  let data = null;
  if (contentType.includes("application/json")) {
    try {
      data = await response.json();
    } catch {
      data = null;
    }
  }

  if (response.status === 401 && !skipUnauthorizedHandler && unauthorizedHandler) {
    unauthorizedHandler();
  }

  if (!response.ok) {
    const parsed = parseApiError(
      data,
      `Request failed with status ${response.status}`
    );
    throw new ApiError(parsed.message, {
      status: response.status,
      code: parsed.code,
      detail: parsed.detail,
    });
  }

  return data;
}
