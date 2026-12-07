"""Metric helpers for the CIVICFLOW benchmark (no invented numbers)."""
from __future__ import annotations

from typing import Iterable


def precision_recall_f1(predicted: set, ground_truth: set) -> dict[str, float | int]:
    tp = len(predicted & ground_truth)
    fp = len(predicted - ground_truth)
    fn = len(ground_truth - predicted)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return {
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def reconstruction_accuracy(per_scenario_equal: Iterable[bool]) -> dict[str, float | int]:
    flags = list(per_scenario_equal)
    correct = sum(1 for f in flags if f)
    total = len(flags)
    return {
        "scenarios": total,
        "exact_reconstructions": correct,
        "accuracy": round(correct / total, 4) if total else 0.0,
    }


def replay_success_rate(statuses: Iterable[str]) -> dict[str, float | int]:
    items = list(statuses)
    ok = sum(1 for s in items if s == "success")
    return {
        "runs": len(items),
        "successful": ok,
        "success_rate": round(ok / len(items), 4) if items else 0.0,
    }
