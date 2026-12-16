import assert from "node:assert/strict";
import test from "node:test";
import { API_BASE_URL, resolveApiBaseUrl } from "../src/api/client.js";

test("resolveApiBaseUrl distinguishes unset, empty, whitespace, and explicit URLs", () => {
  assert.equal(resolveApiBaseUrl(undefined), "http://localhost:8000");
  assert.equal(resolveApiBaseUrl(null), "http://localhost:8000");

  // Explicitly empty or whitespace-only supports same-origin reverse proxying (Nginx /api)
  assert.equal(resolveApiBaseUrl(""), "");
  assert.equal(resolveApiBaseUrl("   "), "");

  // Configured URLs strip trailing slashes cleanly
  assert.equal(
    resolveApiBaseUrl("http://localhost:8000"),
    "http://localhost:8000"
  );
  assert.equal(
    resolveApiBaseUrl("http://localhost:8000/"),
    "http://localhost:8000"
  );
  assert.equal(
    resolveApiBaseUrl("  https://api.syllabuspilot.example///  "),
    "https://api.syllabuspilot.example"
  );

  // Under Node test runtime without Vite env injection, API_BASE_URL defaults cleanly
  assert.equal(API_BASE_URL, "http://localhost:8000");
});
