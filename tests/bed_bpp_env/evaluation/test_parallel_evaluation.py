"""Tests the module `parallel_evaluation`."""

import dataclasses
import threading
from pathlib import Path

import pytest

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.evaluation.packing_plan_evaluator import PackingPlanEvaluator
from bed_bpp_env.evaluation.parallel_evaluation import evaluate_in_parallel, sort_packing_plans_by_order_size
from bed_bpp_env.utils import getPathToExampleData


@pytest.fixture(scope="module")
def orders() -> dict[str, Order]:
    """The orders of `5_bed-bpp.json` with their IDs as keys. The numbers of items are 26, 44, 38, 34 and 58."""
    order_sequence = load_order_sequence(getPathToExampleData() / "5_bed-bpp.json")
    return {order.id: order for order in order_sequence}


@pytest.fixture(scope="module")
def packing_plans() -> list[PackingPlan]:
    """The packing plans of `packing_plan_5-bed-bpp.json`."""
    return load_packing_plan_sequence(getPathToExampleData() / "packing_plan_5-bed-bpp.json")


def test_sort_packing_plans_by_order_size(orders: dict[str, Order], packing_plans: list[PackingPlan]) -> None:
    """Tests whether the packing plan of the order with the most items is first."""
    sorted_packing_plans = sort_packing_plans_by_order_size(packing_plans, orders)

    assert [plan.id for plan in sorted_packing_plans] == ["00100004", "00100001", "00100002", "00100003", "00100408"]
    number_of_items = [len(orders[plan.id].item_sequence) for plan in sorted_packing_plans]
    assert number_of_items == [58, 44, 38, 34, 26]


def test_sort_packing_plans_by_order_size_does_not_change_the_given_list(
    orders: dict[str, Order], packing_plans: list[PackingPlan]
) -> None:
    """Tests whether a new list is returned, since the order of the given list defines the order of the results."""
    ids_before = [plan.id for plan in packing_plans]

    sorted_packing_plans = sort_packing_plans_by_order_size(packing_plans, orders)

    assert sorted_packing_plans is not packing_plans
    assert [plan.id for plan in packing_plans] == ids_before
    assert sorted(plan.id for plan in sorted_packing_plans) == sorted(ids_before)


def test_sort_packing_plans_by_order_size_uses_the_order_not_the_packing_plan(
    orders: dict[str, Order], packing_plans: list[PackingPlan]
) -> None:
    """Tests whether the number of items in the order counts, not the number of placed items in the packing plan."""
    # the packing plan of the biggest order contains only one action, but its order still has 58 items
    shortened = [
        dataclasses.replace(plan, actions=plan.actions[:1]) if plan.id == "00100004" else plan for plan in packing_plans
    ]

    assert sort_packing_plans_by_order_size(shortened, orders)[0].id == "00100004"


def test_sort_packing_plans_by_order_size_keeps_the_order_of_equal_sizes(
    orders: dict[str, Order], packing_plans: list[PackingPlan]
) -> None:
    """Tests whether orders with the same number of items keep their order in the given list."""
    same_size_orders = {
        order_id: dataclasses.replace(order, item_sequence=order.item_sequence[:10])
        for order_id, order in orders.items()
    }

    sorted_packing_plans = sort_packing_plans_by_order_size(packing_plans, same_size_orders)

    assert [plan.id for plan in sorted_packing_plans] == [plan.id for plan in packing_plans]


def test_sort_packing_plans_by_order_size_with_no_packing_plans(orders: dict[str, Order]) -> None:
    """Tests whether an empty list is returned for an empty list."""
    assert sort_packing_plans_by_order_size([], orders) == []


class FakeStabilityCheck:
    """
    Replaces the Blender stability check: it writes a stable result to `stability.txt` and records the order of the
    calls. The packing plans in `failing_ids` raise an error.
    """

    def __init__(self, output_dir: Path, failing_ids: tuple[str, ...] = ()) -> None:
        self.output_dir = output_dir
        self.failing_ids = failing_ids
        self.called_ids: list[str] = []
        self._lock = threading.Lock()

    def __call__(self, packing_plan: PackingPlan) -> None:
        with self._lock:
            self.called_ids.append(packing_plan.id)
            if packing_plan.id in self.failing_ids:
                raise RuntimeError(f"blender failed for {packing_plan.id}")
            with open(self.output_dir / "stability.txt", "a") as file:
                file.write(f"{packing_plan.id}:{{'mean_z-movements/m': 0.0, 'max_z-movements/m': 0.001}}\n")


def expected_kpis(
    tmp_path: Path, orders: dict[str, Order], packing_plans: list[PackingPlan], ids: list[str]
) -> list[dict]:
    """Returns the KPIs of the given packing plans calculated sequentially, as reference."""
    evaluator = PackingPlanEvaluator(tmp_path)
    packing_plans_by_id = {plan.id: plan for plan in packing_plans}
    return [evaluator.evaluate(packing_plans_by_id[order_id], orders[order_id]) for order_id in ids]


def test_evaluate_in_parallel(tmp_path: Path, orders: dict[str, Order], packing_plans: list[PackingPlan]) -> None:
    """Tests whether the KPIs are the same as calculated sequentially and in the order of the given packing plans."""
    stability_check = FakeStabilityCheck(tmp_path)

    result = evaluate_in_parallel(packing_plans, orders, stability_check, tmp_path, number_of_workers=2)

    ids = [plan.id for plan in packing_plans]
    assert [kpis["order_id"] for kpis in result.kpis] == ids
    assert result.kpis == expected_kpis(tmp_path, orders, packing_plans, ids)
    assert result.failed_packing_plan_ids == []


def test_evaluate_in_parallel_starts_with_the_biggest_order(
    tmp_path: Path, orders: dict[str, Order], packing_plans: list[PackingPlan]
) -> None:
    """Tests whether the stability checks are started from the biggest to the smallest order with a single worker."""
    stability_check = FakeStabilityCheck(tmp_path)

    evaluate_in_parallel(packing_plans, orders, stability_check, tmp_path, number_of_workers=1)

    assert stability_check.called_ids == ["00100004", "00100001", "00100002", "00100003", "00100408"]


def test_evaluate_in_parallel_with_failing_stability_check(
    tmp_path: Path, orders: dict[str, Order], packing_plans: list[PackingPlan]
) -> None:
    """Tests whether a failing stability check is reported and the other packing plans are still evaluated."""
    stability_check = FakeStabilityCheck(tmp_path, failing_ids=("00100002",))

    result = evaluate_in_parallel(packing_plans, orders, stability_check, tmp_path, number_of_workers=2)

    assert result.failed_packing_plan_ids == ["00100002"]
    assert [kpis["order_id"] for kpis in result.kpis] == ["00100408", "00100001", "00100003", "00100004"]


def test_evaluate_in_parallel_with_failing_kpi_calculation(
    tmp_path: Path, orders: dict[str, Order], packing_plans: list[PackingPlan]
) -> None:
    """Tests whether an error in the KPI calculation, e.g., an unknown target, is reported."""
    order = orders["00100003"]
    orders_with_unknown_target = {
        **orders,
        "00100003": dataclasses.replace(order, properties=dataclasses.replace(order.properties, target="unknown")),
    }

    result = evaluate_in_parallel(
        packing_plans, orders_with_unknown_target, FakeStabilityCheck(tmp_path), tmp_path, number_of_workers=2
    )

    assert result.failed_packing_plan_ids == ["00100003"]
    assert [kpis["order_id"] for kpis in result.kpis] == ["00100408", "00100001", "00100002", "00100004"]
