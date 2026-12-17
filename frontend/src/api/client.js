export function resolveApiBaseUrl(rawUrl) {
  if (rawUrl === undefined || rawUrl === null) {
    return "http://localhost:8000";
  }
  const trimmed = String(rawUrl).trim();
  if (trimmed === "") {
    return "";
  }
  return trimmed.replace(/\/+$/, "");
}

export const API_BASE_URL = resolveApiBaseUrl(import.meta.env?.VITE_API_URL);

export function resolveWsBaseUrl(
  apiBaseUrl = API_BASE_URL,
  locationLike = typeof window !== "undefined" ? window.location : undefined
) {
  const cleaned = resolveApiBaseUrl(apiBaseUrl);
  if (cleaned) {
    if (/^https:\/\//i.test(cleaned)) {
      return cleaned.replace(/^https:\/\//i, "wss://");
    }
    if (/^http:\/\//i.test(cleaned)) {
      return cleaned.replace(/^http:\/\//i, "ws://");
    }
    if (/^wss?:\/\//i.test(cleaned)) {
      return cleaned;
    }
  }

  if (locationLike && typeof locationLike.host === "string" && locationLike.host) {
    const wsProtocol = locationLike.protocol === "https:" ? "wss:" : "ws:";
    return `${wsProtocol}//${locationLike.host}`;
  }

  return "";
}

export function buildWebSocketUrl(
  path,
  queryParams = {},
  {
    apiBaseUrl = API_BASE_URL,
    locationLike = typeof window !== "undefined" ? window.location : undefined,
  } = {}
) {
  const normalizedPath = String(path || "").startsWith("/")
    ? String(path)
    : `/${String(path || "")}`;
  const base = resolveWsBaseUrl(apiBaseUrl, locationLike);
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(queryParams || {})) {
    if (value !== undefined && value !== null && String(value) !== "") {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  return `${base}${normalizedPath}${qs ? `?${qs}` : ""}`;
}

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

export function parseApiError(data, fallbackMessage) {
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

function sanitizeDownloadFilename(rawName, fallbackFilename = "download") {
  if (typeof rawName !== "string") return fallbackFilename;
  const withoutControls = rawName.replace(/[\u0000-\u001f\u007f]/g, "").trim();
  const baseName = withoutControls.split(/[\\/]/).pop()?.trim() || "";
  if (!baseName || baseName === "." || baseName === "..") {
    return fallbackFilename;
  }
  return baseName;
}

export function extractFilenameFromContentDisposition(
  headerValue,
  fallbackFilename = "download"
) {
  if (!headerValue || typeof headerValue !== "string") {
    return fallbackFilename;
  }

  // Prefer RFC 5987 filename* when present, then fall back to quoted or unquoted filename=.
  const extendedMatch = headerValue.match(/filename\*\s*=\s*([^;]+)/i);
  if (extendedMatch) {
    let rawExt = extendedMatch[1].trim();
    const charsetSplit = rawExt.match(/^[^']*''(.+)$/);
    if (charsetSplit) {
      rawExt = charsetSplit[1];
    }
    rawExt = rawExt.replace(/^["']|["']$/g, "");
    try {
      rawExt = decodeURIComponent(rawExt);
    } catch {
      // Keep raw value if percent-decoding fails cleanly.
    }
    return sanitizeDownloadFilename(rawExt, fallbackFilename);
  }

  const basicMatch = headerValue.match(
    /filename\s*=\s*(?:"([^"]*)"|'([^']*)'|([^;\s]+))/i
  );
  if (basicMatch) {
    const rawBasic = basicMatch[1] ?? basicMatch[2] ?? basicMatch[3] ?? "";
    return sanitizeDownloadFilename(rawBasic, fallbackFilename);
  }

  return fallbackFilename;
}

async function readJsonSafely(response) {
  const contentType = response.headers?.get?.("content-type") || "";
  if (!contentType.includes("application/json")) {
    return null;
  }
  try {
    return await response.json();
  } catch {
    return null;
  }
}

async function performAuthenticatedFetch(path, options = {}) {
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

  if (response.status === 401 && !skipUnauthorizedHandler && unauthorizedHandler) {
    unauthorizedHandler();
  }

  if (!response.ok) {
    const errorData = await readJsonSafely(response);
    const parsed = parseApiError(
      errorData,
      `Request failed with status ${response.status}`
    );
    throw new ApiError(parsed.message, {
      status: response.status,
      code: parsed.code,
      detail: parsed.detail,
    });
  }

  return response;
}

export async function apiRequest(path, options = {}) {
  const response = await performAuthenticatedFetch(path, options);
  return readJsonSafely(response);
}

export async function apiDownloadBlob(path, options = {}) {
  const { fallbackFilename = "download", ...fetchOptions } = options;
  const response = await performAuthenticatedFetch(path, {
    ...fetchOptions,
    method: fetchOptions.method || "GET",
  });

  const blob = await response.blob();
  const contentDisposition = response.headers?.get?.("content-disposition") || "";
  const filename = extractFilenameFromContentDisposition(
    contentDisposition,
    fallbackFilename
  );

  return { blob, filename };
}
