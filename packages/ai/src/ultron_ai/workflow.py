"""Custom deterministic DAG / state-graph workflow engine with optional LangGraph hook."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from ultron_common.errors import StateTransitionError


class WorkflowBudgetError(StateTransitionError):
    """Raised when step, token, or time budgets are exceeded."""


class WorkflowCycleError(StateTransitionError):
    """Raised when a cycle is detected in a DAG or max node visits are exceeded."""


class WorkflowState(BaseModel):
    """Mutable shared state carried across WorkflowGraph nodes."""

    run_id: str
    data: dict[str, Any] = Field(default_factory=dict)
    reports: dict[str, Any] = Field(default_factory=dict)
    trace: list[str] = Field(default_factory=list)
    total_tokens: int = 0
    steps_executed: int = 0
    terminated_reason: str | None = None


NodeHandler = Callable[[WorkflowState], WorkflowState | None]
EdgeCondition = Callable[[WorkflowState], str | None]


@dataclass(frozen=True)
class WorkflowNode:
    node_id: str
    handler: NodeHandler
    description: str = ""


@dataclass(frozen=True)
class WorkflowEdge:
    source: str
    target: str


class WorkflowExecutionResult(BaseModel):
    """Final outcome of a WorkflowGraph execution."""

    run_id: str
    completed: bool
    steps_executed: int
    total_tokens: int
    elapsed_ms: float
    trace: list[str]
    reports: dict[str, Any]
    data: dict[str, Any]
    terminated_reason: str | None = None


@dataclass
class WorkflowGraph:
    """Deterministic DAG / state-graph execution engine with cycle & resource caps."""

    name: str = "ultron_workflow"
    max_steps: int = 64
    max_tokens: int = 32_000
    max_seconds: float = 30.0
    max_node_visits: int = 1
    _nodes: dict[str, WorkflowNode] = field(default_factory=dict)
    _edges: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    _conditional_edges: dict[str, tuple[EdgeCondition, dict[str, str]]] = field(default_factory=dict)
    _entry_node: str | None = None

    def add_node(self, node_id: str, handler: NodeHandler, *, description: str = "") -> WorkflowGraph:
        if node_id in self._nodes:
            raise ValueError(f"Duplicate node_id: {node_id}")
        self._nodes[node_id] = WorkflowNode(node_id=node_id, handler=handler, description=description)
        if self._entry_node is None:
            self._entry_node = node_id
        return self

    def set_entry_point(self, node_id: str) -> WorkflowGraph:
        if node_id not in self._nodes:
            raise ValueError(f"Unknown entry node: {node_id}")
        self._entry_node = node_id
        return self

    def add_edge(self, source: str, target: str) -> WorkflowGraph:
        if source not in self._nodes or target not in self._nodes:
            raise ValueError(f"Both endpoints must exist before adding edge {source} -> {target}")
        if target not in self._edges[source]:
            self._edges[source].append(target)
        return self

    def add_conditional_edges(
        self,
        source: str,
        condition: EdgeCondition,
        mapping: dict[str, str],
    ) -> WorkflowGraph:
        if source not in self._nodes:
            raise ValueError(f"Unknown source node: {source}")
        for target in mapping.values():
            if target != "__END__" and target not in self._nodes:
                raise ValueError(f"Unknown conditional target node: {target}")
        self._conditional_edges[source] = (condition, dict(mapping))
        return self

    def validate_dag(self) -> list[str]:
        """Verify graph is acyclic (Kahn's algorithm) and return deterministic topological order."""
        indegree: dict[str, int] = {nid: 0 for nid in self._nodes}
        adj: dict[str, list[str]] = defaultdict(list)

        for src, targets in self._edges.items():
            for tgt in targets:
                adj[src].append(tgt)
                indegree[tgt] += 1

        for src, (_cond, mapping) in self._conditional_edges.items():
            for tgt in mapping.values():
                if tgt != "__END__" and tgt not in adj[src]:
                    adj[src].append(tgt)
                    indegree[tgt] += 1

        queue: deque[str] = deque(sorted(nid for nid, deg in indegree.items() if deg == 0))
        order: list[str] = []
        while queue:
            cur = queue.popleft()
            order.append(cur)
            for nxt in sorted(adj[cur]):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)

        if len(order) != len(self._nodes):
            raise WorkflowCycleError(f"Cycle detected in WorkflowGraph '{self.name}'")
        return order

    def run(self, initial_state: WorkflowState) -> WorkflowExecutionResult:
        """Execute graph deterministically honoring step, token, time, and cycle caps."""
        if not self._nodes or self._entry_node is None:
            return WorkflowExecutionResult(
                run_id=initial_state.run_id,
                completed=True,
                steps_executed=0,
                total_tokens=initial_state.total_tokens,
                elapsed_ms=0.0,
                trace=[],
                reports=dict(initial_state.reports),
                data=dict(initial_state.data),
            )

        self.validate_dag()
        t0 = time.perf_counter()
        state = WorkflowState(
            run_id=initial_state.run_id,
            data=dict(initial_state.data),
            reports=dict(initial_state.reports),
            trace=list(initial_state.trace),
            total_tokens=initial_state.total_tokens,
            steps_executed=initial_state.steps_executed,
            terminated_reason=initial_state.terminated_reason,
        )
        visits: dict[str, int] = defaultdict(int)
        ready_queue: deque[str] = deque([self._entry_node])
        enqueued: set[str] = {self._entry_node}

        # Precompute static indegrees so multi-parent join nodes run after predecessors
        indegree: dict[str, int] = {nid: 0 for nid in self._nodes}
        for src, targets in self._edges.items():
            for tgt in targets:
                if src != tgt:
                    indegree[tgt] += 1

        completed_parents: dict[str, int] = defaultdict(int)

        while ready_queue:
            elapsed = time.perf_counter() - t0
            if elapsed > self.max_seconds:
                state.terminated_reason = f"TIME_CAP_EXCEEDED ({self.max_seconds}s)"
                break
            if state.steps_executed >= self.max_steps:
                state.terminated_reason = f"STEP_CAP_EXCEEDED ({self.max_steps})"
                break
            if state.total_tokens > self.max_tokens:
                state.terminated_reason = f"TOKEN_CAP_EXCEEDED ({self.max_tokens})"
                break

            node_id = ready_queue.popleft()
            enqueued.discard(node_id)
            visits[node_id] += 1
            if visits[node_id] > self.max_node_visits:
                raise WorkflowCycleError(
                    f"Node '{node_id}' exceeded max_node_visits={self.max_node_visits}"
                )

            node = self._nodes[node_id]
            updated = node.handler(state)
            if updated is not None:
                state = updated
            state.steps_executed += 1
            state.trace.append(node_id)

            if state.total_tokens > self.max_tokens:
                state.terminated_reason = f"TOKEN_CAP_EXCEEDED ({self.max_tokens})"
                break

            next_nodes: list[str] = []
            if node_id in self._conditional_edges:
                cond_fn, mapping = self._conditional_edges[node_id]
                key = cond_fn(state)
                if key is not None and key in mapping:
                    target = mapping[key]
                    if target != "__END__":
                        next_nodes.append(target)
            else:
                next_nodes.extend(self._edges.get(node_id, []))

            for nxt in next_nodes:
                completed_parents[nxt] += 1
                required = max(1, indegree.get(nxt, 0))
                if completed_parents[nxt] >= required and nxt not in enqueued and visits[nxt] < self.max_node_visits:
                    ready_queue.append(nxt)
                    enqueued.add(nxt)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return WorkflowExecutionResult(
            run_id=state.run_id,
            completed=state.terminated_reason is None,
            steps_executed=state.steps_executed,
            total_tokens=state.total_tokens,
            elapsed_ms=elapsed_ms,
            trace=list(state.trace),
            reports=dict(state.reports),
            data=dict(state.data),
            terminated_reason=state.terminated_reason,
        )

    def to_langgraph_state_graph(self) -> Any:
        """Optional compatibility adapter returning a compiled LangGraph StateGraph if installed."""
        try:
            from langgraph.graph import END, START, StateGraph  # type: ignore[import-not-found]
        except ImportError:
            return None

        graph: Any = StateGraph(dict)
        for node_id, node in self._nodes.items():

            def _wrapped(raw: dict[str, Any], _handler: NodeHandler = node.handler) -> dict[str, Any]:
                st = WorkflowState(**raw)
                res = _handler(st) or st
                return res.model_dump()

            graph.add_node(node_id, _wrapped)

        if self._entry_node:
            graph.add_edge(START, self._entry_node)
        for src, targets in self._edges.items():
            if not targets and src not in self._conditional_edges:
                graph.add_edge(src, END)
            for tgt in targets:
                graph.add_edge(src, tgt)
        for src, (cond_fn, mapping) in self._conditional_edges.items():
            resolved = {k: (END if v == "__END__" else v) for k, v in mapping.items()}
            graph.add_conditional_edges(
                src,
                lambda raw, _c=cond_fn: _c(WorkflowState(**raw)) or "__END__",
                resolved,
            )
        return graph.compile()
