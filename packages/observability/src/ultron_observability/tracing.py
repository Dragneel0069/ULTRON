"""OpenTelemetry tracer wrapper with safe no-op fallback when collector is disabled."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider


class TracerWrapper:
    """Thin wrapper over OpenTelemetry tracer supporting safe offline/no-op spans."""

    def __init__(self, service_name: str = "ultron", *, enabled: bool = False) -> None:
        self.service_name = service_name
        self.enabled = enabled
        self._tracer: Any = None
        if enabled:
            provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
            trace.set_tracer_provider(provider)
            self._tracer = trace.get_tracer(service_name)
        else:
            self._tracer = trace.get_tracer(service_name)

    @contextmanager
    def span(self, name: str, attributes: dict[str, Any] | None = None) -> Iterator[Any]:
        if not self.enabled or self._tracer is None:
            yield None
            return
        with self._tracer.start_as_current_span(name) as current_span:
            if attributes:
                for k, v in attributes.items():
                    if isinstance(v, (str, bool, int, float)):
                        current_span.set_attribute(k, v)
            yield current_span
