"""Currency-pair conversion path solver across FX and Gold quotes."""

import math
from collections import deque
from collections.abc import Mapping

from ultron_common.errors import UniverseValidationError
from ultron_common.schemas import FxRateLookup


def _normalize_rate_graph(
    fx_rates: FxRateLookup | Mapping[str, float],
) -> dict[str, dict[str, float]]:
    raw_rates = fx_rates.rates if isinstance(fx_rates, FxRateLookup) else fx_rates
    graph: dict[str, dict[str, float]] = {}

    for raw_pair, rate in raw_rates.items():
        if not math.isfinite(rate) or rate <= 0:
            continue
        cleaned = raw_pair.strip().upper().replace("/", "").replace("_", "").replace("-", "")
        if len(cleaned) != 6 or not cleaned.isalpha():
            continue
        base, quote = cleaned[:3], cleaned[3:]
        if base == quote:
            continue
        graph.setdefault(base, {})[quote] = float(rate)
        graph.setdefault(quote, {})[base] = 1.0 / float(rate)
    return graph


def solve_conversion_rate(
    from_ccy: str,
    to_ccy: str,
    fx_rates: FxRateLookup | Mapping[str, float],
) -> tuple[float, list[str]]:
    """Find a conversion multiplier from `from_ccy` to `to_ccy` using direct, inverse, or triangulated paths.

    Returns (multiplier, path_currencies).
    Raises UniverseValidationError if no valid conversion path exists.
    """
    src = from_ccy.strip().upper()
    dst = to_ccy.strip().upper()
    if len(src) != 3 or len(dst) != 3 or not src.isalpha() or not dst.isalpha():
        raise UniverseValidationError(f"Invalid currency code in conversion: {from_ccy} -> {to_ccy}")
    if src == dst:
        return 1.0, [src]

    graph = _normalize_rate_graph(fx_rates)
    if src in graph and dst in graph[src]:
        return graph[src][dst], [src, dst]

    # Prefer USD then EUR triangulation before general shortest-hop BFS
    for pivot in ("USD", "EUR"):
        if pivot in graph.get(src, {}) and dst in graph.get(pivot, {}):
            rate = graph[src][pivot] * graph[pivot][dst]
            return rate, [src, pivot, dst]

    queue: deque[tuple[str, float, list[str]]] = deque([(src, 1.0, [src])])
    visited: set[str] = {src}
    while queue:
        curr, mult, path = queue.popleft()
        for nxt, edge_rate in sorted(graph.get(curr, {}).items()):
            if nxt in visited:
                continue
            new_mult = mult * edge_rate
            new_path = [*path, nxt]
            if nxt == dst:
                return new_mult, new_path
            visited.add(nxt)
            queue.append((nxt, new_mult, new_path))

    raise UniverseValidationError(
        f"No FX conversion path available from '{src}' to '{dst}'",
        details={"from_ccy": src, "to_ccy": dst},
    )


def convert_amount(
    amount: float,
    from_ccy: str,
    to_ccy: str,
    fx_rates: FxRateLookup | Mapping[str, float],
) -> float:
    """Convert `amount` from `from_ccy` into `to_ccy` using available FX quotes."""
    rate, _ = solve_conversion_rate(from_ccy, to_ccy, fx_rates)
    return float(amount) * rate
