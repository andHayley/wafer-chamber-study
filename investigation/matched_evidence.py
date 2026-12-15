"""Canonical matched evidence export and deterministic tie breaks."""
import hashlib
import json
from semidataagent.causal_agent_v3 import PacketTools
from semidataagent.process_tool_baseline import _key
from semidataagent.yield_assessment import baseline_status


VERSION = "process-matched-table-v1"
COLUMNS = [
    "evidence_id", "chamber_id", "step", "recipe", "window_ref", "target_wafers_ref",
    "other_lot_exposed_n", "other_lot_control_n", "concurrent", "earlier_same_chamber",
    "target_mean_loss", "yield_loss_pp", "yield_context_score", "process_strength",
    "observed", "evaluable", "alarm_measurements", "prior_derived_alarms", "series_ref",
    "yield_assessment", "support_codes", "gap_codes",
]
COMPARISON = ["status", "exposed_n", "control_n", "loss_gap", "score"]
FAMILY = [
    "parameter_ref", "observed", "evaluable", "evaluable_wafer_count", "alarm_wafers",
    "median_z", "parameter_strength", "spc_strength", "measurement_time_ref",
]


def serialize_table(table):
    """Canonical UTF-8 JSON text to insert verbatim in every model's input."""
    return json.dumps(table, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


class ReferenceList:
    """Deduplicate repeated sequences without hiding their contents from the model."""
    def __init__(self):
        self.values = []
        self.indices = {}

    def insert(self, value):
        key = serialize_table(value)
        if key not in self.indices:
            self.indices[key] = len(self.values)
            self.values.append(value)
        return self.indices[key]


def eligible_cards(packet):
    # PacketTools accepts a legacy ranking field to build other tool views. None
    # of its old candidate scores or alternative ordered lists enter this task.
    tools = PacketTools({**packet, "rankings": {"context": []}})
    cards = tools.cards(sorted(tools.allowed, key=int))
    return sorted(cards, key=lambda c: (int(c["candidate_id"]), c["route_step_id"],
                                        c["recipe_id"], c["window_start"], c["evidence_id"]))


def comparison(group):
    return [group["status"], group["exposed_n"], group["control_n"], group["gap"], group["score"]]


def build_table(packet):
    """Project a truth-blind packet into a complete, neutrally ordered candidate table."""
    windows, paths, parameters = ReferenceList(), ReferenceList(), ReferenceList()
    series_groups, measurement_ranges = ReferenceList(), ReferenceList()
    rows = []
    for card in eligible_cards(packet):
        process, outcome = card["process"], card["yield_evidence"]
        families = []
        for family in process["families"]:
            source, chamber, product, recipe, step, parameter = family["series_key"]
            if (chamber, product, recipe, step) != (str(card["candidate_id"]), str(packet["product_id"]),
                                                     str(card["recipe_id"]), str(card["route_step_id"])):
                raise ValueError("A parameter series belongs to a different candidate context")
            param_ref = parameters.insert([source, parameter, family["parameter_name"], family["unit"]])
            time_ref = measurement_ranges.insert([family["measurement_time_min"], family["measurement_time_max"]])
            families.append([param_ref, family["observed"], family["evaluable"], family["wafer_count"],
                             family["alarm_wafers"], family["median_z"], family["parameter_strength"],
                             family["spc_strength"], time_ref])
        window_ref = windows.insert([card["window_start"], card["window_end"]])
        path_ref = paths.insert(sorted(card["target_wafer_ids"]))
        rows.append([
            card["evidence_id"], card["candidate_id"], card["route_step_id"], card["recipe_id"],
            window_ref, path_ref, card["cross_lot_exposed"], card["cross_lot_control"],
            comparison(outcome["concurrent"]), comparison(outcome["earlier_same_chamber"]),
            outcome["target_mean_loss"], outcome["yield_loss_pp"], card["context_score"],
            process["strength"], process["observed_measurements"], process["evaluable_measurements"],
            process["alarm_measurements"], card["prior_alarm_measurements"], series_groups.insert(families),
            card["yield_assessment"]["status"], card["support_codes"], card["gap_codes"],
        ])
    if not rows or len({row[0] for row in rows}) != len(rows):
        raise ValueError("Empty table or duplicate context evidence ID")
    return {
        "schema": VERSION,
        "case": {
            "lot_id": packet["lot_id"], "product_id": packet["product_id"], "test_start": packet["start"],
            "test_end_exclusive": packet["end"], "target_wafers": sorted(packet["target_ids"]),
            "target_yield_percent": packet["target_yield_percent"],
            "historical_baseline_yield_percent": packet["historical_baseline_yield_percent"],
            "historical_baseline_n": packet["historical_baseline_n"], "baseline_status": baseline_status(packet),
        },
        "guide": {
            "row_unit": "One chamber, step, recipe and processing window; rows in chamber ID order.",
            "references": "All *_ref fields are zero-based indexes into the named lists. Cite evidence_id.",
            "concurrent": "Same product, step, recipe and period, alternative chambers.",
            "earlier_same_chamber": "Same product, step, recipe and chamber in the preceding reference period.",
            "loss_gap": "Mean scaled yield loss on exposed wafers minus controls. Positive favors suspicion; a null gap is unevaluable.",
            "yield_loss_pp": "Mean control yield minus mean target yield, percentage points.",
            "target_mean_loss": "Mean clipped per-wafer loss scaled to a 10 percentage-point drop from baseline.",
            "yield_context_score": "Yield-only association for this context; larger values reflect stronger positive comparisons.",
            "process_strength": "Max per-series parameter/SPC support. Alarm history is derived SPC, not an independent source. Null median_z denotes no evaluated points.",
            "target_wafers_ref": "Use target_wafers_by_path to examine shared exposures. Process counts and measurement times describe this chamber/step/recipe in the target lot and can repeat across its lookback windows.",
        },
        "columns": COLUMNS, "comparison_columns": COMPARISON, "series_columns": FAMILY,
        "parameter_columns": ["source", "parameter_id", "name", "unit"],
        "windows": windows.values, "target_wafers_by_path": paths.values,
        "parameters": parameters.values, "measurement_time_ranges": measurement_ranges.values,
        "series": series_groups.values, "rows": rows,
    }


def row_views(table):
    if (table["schema"] != VERSION or list(table["columns"]) != COLUMNS
            or list(table["comparison_columns"]) != COMPARISON):
        raise ValueError("Unexpected table schema")
    return (dict(zip(COLUMNS, row, strict=True)) for row in table["rows"])


def context_owners(table):
    return {row["evidence_id"]: str(row["chamber_id"]) for row in row_views(table)}


def frozen_key(row):
    def as_group(field):
        status, _, _, gap, score = row[field]
        return {"status": status, "gap": gap, "score": score}

    # Construct the native rule's exact inputs exclusively from the displayed
    # row. In particular the score is not rounded before lexicographic ties.
    return _key({
        "yield_evidence": {field: as_group(field) for field in ("concurrent", "earlier_same_chamber")},
        "process": {"strength": row["process_strength"], "evaluable_measurements": row["evaluable"]},
        "context_score": row["yield_context_score"], "gap_codes": row["gap_codes"],
    })


def rank_table(table, top_k=10):
    if top_k < 1:
        raise ValueError("top_k must be positive")
    best = {}
    for row in row_views(table):
        chamber = str(row["chamber_id"])
        pair = frozen_key(row), row["evidence_id"]
        if chamber not in best or pair > best[chamber]:
            best[chamber] = pair
    ordered = sorted(best, key=lambda cid: (best[cid][0], -int(cid)), reverse=True)
    return [{"candidate_id": cid, "context_evidence_id": best[cid][1]} for cid in ordered[:top_k]]
