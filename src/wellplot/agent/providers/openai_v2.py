"""Structured OpenAI Responses transport for Code Mode v2."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from time import perf_counter
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .base import (
    ProviderFailureCategory,
    ProviderMetrics,
    ProviderRequestError,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)

TModel = TypeVar("TModel", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class OpenAIStructuredBackend:
    """Call one injected OpenAI Responses client for structured generation.

    This component intentionally implements only the structured operation used
    by the canonical semantic engine.
    """

    model: str
    client: object

    def __post_init__(self) -> None:
        """Reject an unusable model identifier before provider dispatch."""
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("model must be a non-empty string.")

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[TModel],
    ) -> StructuredGenerationResult[TModel]:
        """Generate one response parsed natively as ``response_model``."""
        if not isinstance(response_model, type) or not issubclass(response_model, BaseModel):
            raise ProviderRequestError(
                ProviderFailureCategory.CONFIGURATION,
                "OpenAI structured output requires a Pydantic response model.",
            )

        responses = getattr(self.client, "responses", None)
        explicit_schema = request.wire_schema is not None
        method_name = "create" if explicit_schema else "parse"
        submit = getattr(responses, method_name, None)
        if not callable(submit):
            raise ProviderRequestError(
                ProviderFailureCategory.CONFIGURATION,
                f"OpenAI structured output requires responses.{method_name}.",
            )

        arguments: dict[str, object] = {
            "model": self.model,
            "instructions": request.system_prompt,
            "input": request.user_prompt,
            "timeout": request.timeout_seconds,
        }
        if request.wire_schema is not None:
            arguments["text"] = {
                "format": {
                    "type": "json_schema",
                    "name": response_model.__name__.lstrip("_"),
                    "schema": _strict_wire_schema(request.wire_schema),
                    "strict": True,
                },
            }
        else:
            arguments["text_format"] = response_model
        if request.temperature is not None:
            arguments["temperature"] = request.temperature
        if request.max_output_tokens is not None:
            arguments["max_output_tokens"] = request.max_output_tokens

        started = perf_counter()
        try:
            response = await submit(**arguments)
        except ProviderRequestError:
            raise
        except Exception as exc:
            raise _map_provider_exception(exc) from None

        parsed = getattr(response, "output_parsed", None)
        if explicit_schema:
            parsed = None
            if getattr(response, "status", None) == "completed" and not _contains_refusal(response):
                parsed = getattr(response, "output_text", None) or None
        if parsed is None:
            category = (
                ProviderFailureCategory.PROVIDER_REJECTED
                if _contains_refusal(response)
                else ProviderFailureCategory.INVALID_RESPONSE
            )
            message = (
                "OpenAI rejected the structured request."
                if category is ProviderFailureCategory.PROVIDER_REJECTED
                else "OpenAI returned no valid structured result."
            )
            raise ProviderRequestError(category, message)

        try:
            if explicit_schema:
                value = response_model.model_validate_json(parsed)
            else:
                value = (
                    parsed
                    if isinstance(parsed, response_model)
                    else response_model.model_validate(parsed)
                )
        except (TypeError, ValidationError):
            raise ProviderRequestError(
                ProviderFailureCategory.INVALID_RESPONSE,
                "OpenAI returned an invalid structured result.",
            ) from None

        usage = getattr(response, "usage", None)
        latency_ms = (perf_counter() - started) * 1000
        metrics = ProviderMetrics(
            input_tokens=_usage_integer(usage, "input_tokens"),
            output_tokens=_usage_integer(usage, "output_tokens"),
            total_tokens=_usage_integer(usage, "total_tokens"),
            latency_ms=latency_ms,
        )
        return StructuredGenerationResult(value=value, metrics=metrics)


def _strict_wire_schema(schema: dict[str, object]) -> dict[str, object]:
    """Require explicit empty argument objects on the native strict wire."""
    result = deepcopy(schema)

    def visit(node: object) -> None:
        if isinstance(node, list):
            for child in node:
                visit(child)
        elif isinstance(node, dict):
            properties = node.get("properties")
            if node.get("type") == "object" and isinstance(properties, dict):
                required = node.get("required", [])
                optional = set(properties) - set(required)
                if optional:
                    arguments = properties.get("arguments")
                    if (
                        optional != {"arguments"}
                        or not isinstance(arguments, dict)
                        or (
                            arguments.get("properties") != {}
                            or arguments.get("additionalProperties") is not False
                        )
                    ):
                        raise ProviderRequestError(
                            ProviderFailureCategory.CONFIGURATION,
                            "OpenAI strict wire schema has unsupported optional fields.",
                        )
                    node["required"] = [*required, "arguments"]
            for child in node.values():
                visit(child)

    visit(result)
    return result


def _map_provider_exception(exc: Exception) -> ProviderRequestError:
    """Map SDK/transport failures to stable redacted provider categories."""
    status_code = _status_code(exc)
    name = type(exc).__name__.casefold()

    if status_code in {401, 403} or "auth" in name:
        category = ProviderFailureCategory.AUTHENTICATION
        message = "OpenAI authentication failed."
    elif status_code == 429 or "ratelimit" in name or "rate_limit" in name:
        category = ProviderFailureCategory.RATE_LIMIT
        message = "OpenAI rate limit reached."
    elif status_code == 408 or isinstance(exc, TimeoutError) or "timeout" in name:
        category = ProviderFailureCategory.TIMEOUT
        message = "OpenAI request timed out."
    elif 500 <= (status_code or 0) <= 599 or "connection" in name:
        category = ProviderFailureCategory.TRANSPORT
        message = "OpenAI transport request failed."
    elif 400 <= (status_code or 0) <= 499 or "badrequest" in name:
        category = ProviderFailureCategory.PROVIDER_REJECTED
        message = "OpenAI rejected the structured request."
    elif isinstance(exc, ValidationError):
        category = ProviderFailureCategory.INVALID_RESPONSE
        message = "OpenAI returned an invalid structured result."
    elif isinstance(exc, (TypeError, ValueError)):
        category = ProviderFailureCategory.CONFIGURATION
        message = "OpenAI structured request configuration is invalid."
    else:
        category = ProviderFailureCategory.TRANSPORT
        message = "OpenAI transport request failed."

    return ProviderRequestError(category, message, status_code=status_code)


def _status_code(exc: Exception) -> int | None:
    """Return only a valid HTTP status code exposed by an SDK exception."""
    value = getattr(exc, "status_code", None)
    if isinstance(value, bool) or not isinstance(value, int) or not 100 <= value <= 599:
        return None
    return value


def _usage_integer(usage: object, field_name: str) -> int | None:
    """Read one reported usage field without inferring unavailable values."""
    if usage is None:
        return None
    value = (
        usage.get(field_name) if isinstance(usage, Mapping) else getattr(usage, field_name, None)
    )
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _contains_refusal(response: object) -> bool:
    """Detect refusal metadata without retaining or exposing its contents."""
    if _field(response, "refusal"):
        return True
    output = _field(response, "output") or ()
    for item in output:
        if _field(item, "type") == "refusal" or _field(item, "refusal"):
            return True
        for content in _field(item, "content") or ():
            if _field(content, "type") == "refusal" or _field(content, "refusal"):
                return True
    return False


def _field(value: object, field_name: str) -> object:
    """Read a field from either an SDK object or a test mapping."""
    if isinstance(value, Mapping):
        return value.get(field_name)
    return getattr(value, field_name, None)


@dataclass(frozen=True, slots=True)
class OpenAIBackendV2:
    """Expose the canonical structured OpenAI transport."""

    model: str
    client: object
    _structured: OpenAIStructuredBackend = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Construct the structured transport delegate."""
        object.__setattr__(self, "_structured", OpenAIStructuredBackend(self.model, self.client))

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[TModel],
    ) -> StructuredGenerationResult[TModel]:
        """Delegate structured generation to the unchanged CM-31 transport."""
        return await self._structured.generate_structured(request, response_model=response_model)


__all__ = ["OpenAIBackendV2", "OpenAIStructuredBackend"]
