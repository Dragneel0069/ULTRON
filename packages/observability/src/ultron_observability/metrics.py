"""Thread-safe Prometheus text exposition metrics registry."""

from collections import defaultdict
from threading import Lock


def _format_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    parts = [f'{k}="{v.replace(chr(34), chr(92) + chr(34))}"' for k, v in labels]
    return "{" + ",".join(parts) + "}"


class MetricsRegistry:
    """Minimal zero-daemon Prometheus registry supporting counters, gauges, and observations."""

    def __init__(self, namespace: str = "ultron") -> None:
        self.namespace = namespace
        self._lock = Lock()
        self._help: dict[str, str] = {}
        self._types: dict[str, str] = {}
        self._counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(dict)
        self._gauges: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(dict)
        self._sums: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(dict)
        self._counts: dict[str, dict[tuple[tuple[str, str], ...], int]] = defaultdict(dict)

    def _full(self, name: str) -> str:
        return name if name.startswith(f"{self.namespace}_") else f"{self.namespace}_{name}"

    @staticmethod
    def _key(labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
        if not labels:
            return ()
        return tuple(sorted((str(k), str(v)) for k, v in labels.items()))

    def inc(
        self,
        name: str,
        value: float = 1.0,
        *,
        labels: dict[str, str] | None = None,
        help_text: str = "",
    ) -> None:
        full = self._full(name)
        key = self._key(labels)
        with self._lock:
            self._types[full] = "counter"
            if help_text:
                self._help[full] = help_text
            self._counters[full][key] = self._counters[full].get(key, 0.0) + value

    def set_gauge(
        self,
        name: str,
        value: float,
        *,
        labels: dict[str, str] | None = None,
        help_text: str = "",
    ) -> None:
        full = self._full(name)
        key = self._key(labels)
        with self._lock:
            self._types[full] = "gauge"
            if help_text:
                self._help[full] = help_text
            self._gauges[full][key] = float(value)

    def observe(
        self,
        name: str,
        value: float,
        *,
        labels: dict[str, str] | None = None,
        help_text: str = "",
    ) -> None:
        full = self._full(name)
        key = self._key(labels)
        with self._lock:
            self._types[full] = "summary"
            if help_text:
                self._help[full] = help_text
            self._sums[full][key] = self._sums[full].get(key, 0.0) + float(value)
            self._counts[full][key] = self._counts[full].get(key, 0) + 1

    def get_counter(self, name: str, labels: dict[str, str] | None = None) -> float:
        full = self._full(name)
        key = self._key(labels)
        with self._lock:
            return self._counters[full].get(key, 0.0)

    def get_gauge(self, name: str, labels: dict[str, str] | None = None) -> float | None:
        full = self._full(name)
        key = self._key(labels)
        with self._lock:
            return self._gauges[full].get(key)

    def render_prometheus_text(self) -> str:
        """Render metrics in Prometheus text exposition format 0.0.4."""
        lines: list[str] = []
        with self._lock:
            all_names = sorted(self._types.keys())
            for full in all_names:
                mtype = self._types[full]
                help_txt = self._help.get(full, f"ULTRON metric {full}")
                lines.append(f"# HELP {full} {help_txt}")
                lines.append(f"# TYPE {full} {mtype}")
                if mtype == "counter":
                    for key, val in sorted(self._counters[full].items()):
                        lines.append(f"{full}{_format_labels(key)} {val}")
                elif mtype == "gauge":
                    for key, val in sorted(self._gauges[full].items()):
                        lines.append(f"{full}{_format_labels(key)} {val}")
                elif mtype == "summary":
                    for key, val in sorted(self._sums[full].items()):
                        lbl = _format_labels(key)
                        lines.append(f"{full}_sum{lbl} {val}")
                        lines.append(f"{full}_count{lbl} {self._counts[full][key]}")
        return "\n".join(lines) + ("\n" if lines else "")


DEFAULT_METRICS = MetricsRegistry()
