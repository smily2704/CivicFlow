"""NetworkX workflow graph construction, validation and export."""
from __future__ import annotations

import heapq
from typing import Any

import networkx as nx

from app.models.schemas import (
    DependencyInstance,
    OperationNode,
    Trace,
    WorkflowEdge,
    WorkflowGraph,
)

CONFIRMED = ("OBSERVED", "INFERRED")


def build_graph(
    session: str,
    traces: list[Trace],
    deps: list[DependencyInstance],
    templates: dict[str, str],
) -> WorkflowGraph:
    ordered = sorted(traces, key=lambda t: t.seq)
    nodes: dict[str, OperationNode] = {}
    for t in ordered:
        op = templates.get(t.id, f"{t.method} {t.path}")
        node = nodes.get(op)
        if node is None:
            method, _, template = op.partition(" ")
            node = OperationNode(id=op, method=method, template=template or op, sample_trace_id=t.id, first_seq=t.seq)
            nodes[op] = node
        node.trace_count += 1
        if t.seq < node.first_seq:
            node.first_seq = t.seq
        if node.sample_trace_id is None:
            node.sample_trace_id = t.id

    agg: dict[tuple[str, str, str], dict[str, Any]] = {}
    rejected: list[dict[str, Any]] = []

    for d in deps:
        if d.confidence not in CONFIRMED:
            rejected.append(
                {
                    "source": d.source_operation,
                    "dest": d.dest_operation,
                    "dest_param": d.dest_param,
                    "confidence": d.confidence,
                    "reason": d.note,
                    "evidence": d.evidence_trace_ids,
                }
            )
            continue
        if d.source_operation == d.dest_operation:
            rejected.append(
                {
                    "source": d.source_operation,
                    "dest": d.dest_operation,
                    "dest_param": d.dest_param,
                    "confidence": d.confidence,
                    "reason": "self-dependency rejected",
                    "evidence": d.evidence_trace_ids,
                }
            )
            continue
        key = (d.source_operation, d.dest_operation, d.dest_param)
        seq = _trace_seq(ordered, d.dest_trace_id)
        g = agg.setdefault(
            key,
            {
                "locations": set(),
                "evidence": set(),
                "confidence": d.confidence,
                "notes": set(),
                "source_path": d.source_path,
                "source_field": d.source_field,
                "first_seq": seq,
            },
        )
        g["locations"].add(d.dest_location)
        g["evidence"].update(d.evidence_trace_ids)
        g["notes"].add(d.note)
        if _rank(d.confidence) < _rank(g["confidence"]):
            g["confidence"] = d.confidence
        if d.source_path and not g["source_path"]:
            g["source_path"] = d.source_path
            g["source_field"] = d.source_field
        g["first_seq"] = min(g["first_seq"], seq)

    # Greedily add edges in observed temporal order, refusing cycles.
    graph = nx.DiGraph()
    graph.add_nodes_from(nodes.keys())
    cycles: list[list[str]] = []
    for key in sorted(agg.keys(), key=lambda k: (agg[k]["first_seq"], k)):
        src, dst, param = key
        g = agg[key]
        if graph.has_edge(src, dst):
            edge = graph.edges[src, dst]
            edge["locations"] = sorted(set(edge["locations"]) | g["locations"])
            edge["evidence"] = sorted(set(edge["evidence"]) | g["evidence"])
            edge["notes"] = sorted(set(edge["notes"]) | g["notes"])
            if _rank(g["confidence"]) < _rank(edge["confidence"]):
                edge["confidence"] = g["confidence"]
            continue
        if dst in graph and src in graph and nx.has_path(graph, dst, src):
            cycles.append([src, dst, src])
            rejected.append(
                {
                    "source": src,
                    "dest": dst,
                    "dest_param": param,
                    "confidence": g["confidence"],
                    "reason": "would create a cycle; edge rejected",
                    "evidence": sorted(g["evidence"]),
                }
            )
            continue
        graph.add_edge(
            src,
            dst,
            locations=sorted(g["locations"]),
            evidence=sorted(g["evidence"]),
            confidence=g["confidence"],
            notes=sorted(g["notes"]),
            source_path=g["source_path"],
            source_field=g["source_field"],
            dest_param=param,
        )

    detected = [[str(n) for n in cyc] for cyc in _find_cycles(graph)]
    valid = not detected

    edges = [
        WorkflowEdge(
            source=src,
            dest=dst,
            source_path=data.get("source_path", ""),
            source_field=data.get("source_field", ""),
            dest_param=data.get("dest_param", ""),
            dest_location="+".join(data.get("locations", [])),
            confidence=data.get("confidence", "OBSERVED"),
            evidence=data.get("evidence", []),
            note="; ".join(data.get("notes", [])),
        )
        for src, dst, data in graph.edges(data=True)
    ]

    return WorkflowGraph(
        session=session,
        nodes=sorted(nodes.values(), key=lambda n: n.first_seq),
        edges=edges,
        order=topological_order(graph, {n.id: n.first_seq for n in nodes.values()}),
        cycles=detected,
        valid=valid,
        rejected=rejected,
    )


def _trace_seq(traces: list[Trace], trace_id: str) -> int:
    for t in traces:
        if t.id == trace_id:
            return t.seq
    return 10**9


def _rank(c: str) -> int:
    return {"OBSERVED": 3, "INFERRED": 2, "AMBIGUOUS": 1, "UNCONFIRMED": 0}.get(c, 0)


def _find_cycles(graph: nx.DiGraph) -> list[list[str]]:
    try:
        return [list(c) for c in nx.simple_cycles(graph)]
    except Exception:
        return []


def topological_order(graph: nx.DiGraph, first_seq: dict[str, int]) -> list[str]:
    """Kahn's algorithm with observed-first-sequence tie breaking."""
    indegree = {n: graph.in_degree(n) for n in graph.nodes}
    heap = [(first_seq.get(n, 10**9), n) for n, d in indegree.items() if d == 0]
    heapq.heapify(heap)
    order: list[str] = []
    while heap:
        _, node = heapq.heappop(heap)
        order.append(node)
        for succ in graph.successors(node):
            indegree[succ] -= 1
            if indegree[succ] == 0:
                heapq.heappush(heap, (first_seq.get(succ, 10**9), succ))
    if len(order) != graph.number_of_nodes():
        # Cycle present: fall back to observed sequence.
        order = sorted(graph.nodes, key=lambda n: first_seq.get(n, 10**9))
    return order


def graph_to_dict(graph: WorkflowGraph) -> dict[str, Any]:
    return graph.model_dump()


def downstream_of(graph: WorkflowGraph, operation: str) -> list[str]:
    g = nx.DiGraph()
    g.add_nodes_from(n.id for n in graph.nodes)
    g.add_edges_from((e.source, e.dest) for e in graph.edges)
    if operation not in g:
        return []
    return sorted(nx.descendants(g, operation) - {operation})
