import json
import re
from typing import Any, Callable

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
import httpx
from pydantic import ValidationError

from app.config import settings
from app.schemas.syllabus import GeminiSyllabusPayload
from app.services.syllabus_errors import SyllabusError
from app.services.syllabus_prompts import (
    SYLLABUS_SYSTEM_INSTRUCTION,
    build_syllabus_extraction_prompt,
)

CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


def _extract_raw_json_dict(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if not cleaned:
        raise SyllabusError(
            status_code=502,
            code="AI_MALFORMED_OUTPUT",
            message="Gemini returned an empty response while parsing the syllabus.",
        )

    fence_match = CODE_FENCE_RE.match(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise SyllabusError(
            status_code=502,
            code="AI_MALFORMED_OUTPUT",
            message="Gemini returned invalid JSON while parsing the syllabus.",
        ) from exc

    if not isinstance(parsed, dict):
        raise SyllabusError(
            status_code=502,
            code="AI_MALFORMED_OUTPUT",
            message="Gemini response JSON was not an object matching the syllabus schema.",
        )
    return parsed


class GeminiSyllabusClient:
    """Isolated wrapper around google-genai for structured syllabus extraction."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: int | None = None,
        client_factory: Callable[[str, int], Any] | None = None,
    ):
        self.api_key = (settings.gemini_api_key if api_key is None else api_key).strip()
        self.model = (settings.gemini_model if model is None else model).strip()
        self.timeout_seconds = (
            settings.gemini_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        self._client_factory = client_factory

    def _create_client(self) -> Any:
        if self._client_factory is not None:
            return self._client_factory(self.api_key, self.timeout_seconds)
        return genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(timeout=self.timeout_seconds * 1000),
        )

    def extract_structure(
        self,
        *,
        course_code: str,
        course_title: str,
        page_count: int,
        extracted_text: str,
    ) -> GeminiSyllabusPayload:
        """Send extracted syllabus text to Gemini and return schema-validated output."""
        if not self.api_key:
            raise SyllabusError(
                status_code=503,
                code="AI_UNAVAILABLE",
                message="Gemini syllabus parsing is not configured on this server.",
            )

        prompt = build_syllabus_extraction_prompt(
            course_code=course_code,
            course_title=course_title,
            page_count=page_count,
            extracted_text=extracted_text,
        )
        config = types.GenerateContentConfig(
            system_instruction=SYLLABUS_SYSTEM_INSTRUCTION,
            temperature=0.1,
            response_mime_type="application/json",
            response_schema=GeminiSyllabusPayload,
            http_options=types.HttpOptions(timeout=self.timeout_seconds * 1000),
        )

        client = self._create_client()
        try:
            response = client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=config,
            )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise SyllabusError(
                status_code=504,
                code="AI_TIMEOUT",
                message="Gemini timed out while analyzing the syllabus. Please try again.",
            ) from exc
        except genai_errors.APIError as exc:
            status_code = getattr(exc, "code", None)
            if status_code == 429:
                raise SyllabusError(
                    status_code=429,
                    code="AI_RATE_LIMITED",
                    message="Gemini rate limit reached. Please wait a moment and try again.",
                ) from exc
            if status_code in (408, 504):
                raise SyllabusError(
                    status_code=504,
                    code="AI_TIMEOUT",
                    message="Gemini timed out while analyzing the syllabus. Please try again.",
                ) from exc
            if status_code in (401, 403):
                raise SyllabusError(
                    status_code=503,
                    code="AI_UNAVAILABLE",
                    message="Gemini authentication is unavailable on the server.",
                ) from exc
            raise SyllabusError(
                status_code=502,
                code="AI_PROVIDER_ERROR",
                message="Gemini failed to process the syllabus request. Please try again.",
            ) from exc
        except (OSError, ConnectionError) as exc:
            raise SyllabusError(
                status_code=503,
                code="AI_UNAVAILABLE",
                message="Could not reach the Gemini service. Please try again later.",
            ) from exc

        raw_text = getattr(response, "text", None)
        if raw_text is None:
            parsed_obj = getattr(response, "parsed", None)
            if isinstance(parsed_obj, GeminiSyllabusPayload):
                return parsed_obj
            raise SyllabusError(
                status_code=502,
                code="AI_MALFORMED_OUTPUT",
                message="Gemini returned no structured output for the syllabus.",
            )

        raw_dict = _extract_raw_json_dict(raw_text)
        try:
            return GeminiSyllabusPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise SyllabusError(
                status_code=502,
                code="AI_MALFORMED_OUTPUT",
                message="Gemini output did not match the expected syllabus JSON schema.",
            ) from exc
