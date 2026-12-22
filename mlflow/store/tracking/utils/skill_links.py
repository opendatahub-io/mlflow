import json
import logging
from collections.abc import Iterator
from typing import Any

from mlflow.entities.span import Span
from mlflow.exceptions import MlflowException
from mlflow.store.entities.span_skill_link import (
    SkillLinkRole,
    SpanSkillLink,
    _validate_span_skill_links,
)
from mlflow.store.workspace.abstract_store import WorkspaceNameValidator
from mlflow.tracing.constant import SpanAttributeKey
from mlflow.tracing.otel.translation import _get_input_value, _parse_int_attribute
from mlflow.utils.validation import _validate_organization_name, _validate_skill_name

_logger = logging.getLogger(__name__)

_SKILL_ATTRIBUTES = (
    SpanAttributeKey.SKILL_WORKSPACE,
    SpanAttributeKey.SKILL_ORGANIZATION,
    SpanAttributeKey.SKILL_NAME,
    SpanAttributeKey.SKILL_VERSION,
    SpanAttributeKey.SKILL_ROLE,
)


def extract_span_skill_links(span: Span) -> list[SpanSkillLink]:
    """Extract skill observations from span attributes and captured input."""
    links = _extract_attribute_skill_links(span)
    links.extend(_extract_marker_skill_links(span))
    return _deduplicate_span_skill_links(links)


def _extract_attribute_skill_links(span: Span) -> list[SpanSkillLink]:
    attributes = span._span.attributes
    if not any(key in attributes for key in _SKILL_ATTRIBUTES):
        return []
    try:
        version = span.get_attribute(SpanAttributeKey.SKILL_VERSION)
        if isinstance(version, str):
            parsed = _parse_int_attribute(attributes[SpanAttributeKey.SKILL_VERSION])
            if parsed is not None:
                version = parsed
        link = SpanSkillLink(
            span_id=span.span_id,
            skill_workspace=span.get_attribute(SpanAttributeKey.SKILL_WORKSPACE),
            skill_organization=(
                span.get_attribute(SpanAttributeKey.SKILL_ORGANIZATION)
                if SpanAttributeKey.SKILL_ORGANIZATION in attributes
                else ""
            ),
            skill_name=span.get_attribute(SpanAttributeKey.SKILL_NAME),
            skill_version=version,
            role=SkillLinkRole(
                span.get_attribute(SpanAttributeKey.SKILL_ROLE)
                if SpanAttributeKey.SKILL_ROLE in attributes
                else SkillLinkRole.ACTIVATION
            ),
        )
        _validate_span_skill_links(span.trace_id, [link])
        _validate_skill_name(link.skill_name)
        _validate_organization_name(link.skill_organization)
        WorkspaceNameValidator.validate(link.skill_workspace)
    except (MlflowException, TypeError, ValueError) as e:
        _logger.warning(
            "Ignoring invalid skill attributes on span %s of trace %s: %s",
            span.span_id,
            span.trace_id,
            e,
        )
        return []
    return [link]


def _extract_marker_skill_links(span: Span) -> list[SpanSkillLink]:
    try:
        captured_input = _get_captured_input(span)
        if captured_input is None:
            return []

        # Import lazily so the tracking store does not load the GenAI API surface at startup.
        from mlflow.genai.skill_content.marker import find_skill_markers

        return [
            SpanSkillLink(
                span_id=span.span_id,
                skill_workspace=marker.workspace,
                skill_organization=marker.organization,
                skill_name=marker.name,
                skill_version=marker.version,
            )
            for text in _iter_input_text_values(captured_input)
            for marker in find_skill_markers(text)
        ]
    except Exception:
        _logger.warning(
            "Failed to extract skill markers from captured input on span %s of trace %s",
            span.span_id,
            span.trace_id,
            exc_info=_logger.isEnabledFor(logging.DEBUG),
        )
        return []


def _get_captured_input(span: Span) -> Any:
    attributes = span._span.attributes
    if SpanAttributeKey.INPUTS in attributes:
        return span.inputs

    events = [
        {"name": event.name, "attributes": dict(event.attributes or {})}
        for event in span._span.events
    ]
    return _get_input_value(dict(attributes), events)


def _iter_input_text_values(value: Any, depth: int = 0) -> Iterator[str]:
    if depth > 20:
        return
    if isinstance(value, str):
        yield value
        candidate = value.lstrip()
        if not candidate.startswith(("{", "[")):
            return
        try:
            decoded = json.loads(candidate)
        except (TypeError, ValueError, RecursionError):
            return
        if isinstance(decoded, (dict, list)):
            yield from _iter_input_text_values(decoded, depth + 1)
    elif isinstance(value, dict):
        for nested in value.values():
            yield from _iter_input_text_values(nested, depth + 1)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            yield from _iter_input_text_values(nested, depth + 1)


def _deduplicate_span_skill_links(links: list[SpanSkillLink]) -> list[SpanSkillLink]:
    deduplicated = {}
    for link in links:
        identity = (
            link.span_id,
            link.skill_workspace,
            link.skill_organization,
            link.skill_name,
            link.skill_version,
        )
        existing = deduplicated.get(identity)
        if existing is None or link.role == SkillLinkRole.ACTIVATION:
            deduplicated[identity] = link
    return list(deduplicated.values())
