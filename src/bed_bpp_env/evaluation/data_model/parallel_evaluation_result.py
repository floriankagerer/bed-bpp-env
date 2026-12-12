from dataclasses import dataclass


@dataclass
class ParallelEvaluationResult:
    """The result of the parallel evaluation of packing plans."""

    kpis: list[dict]
    """The KPIs of the successfully evaluated packing plans, in the order of the given packing plans."""
    failed_packing_plan_ids: list[str]
    """The IDs of the packing plans whose stability check failed in all attempts or whose KPI calculation failed."""
