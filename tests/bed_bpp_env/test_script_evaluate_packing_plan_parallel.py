"""Tests the functions of the script `script_evaluate_packing_plan_parallel`."""

import dataclasses

import pytest

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.script_evaluate_packing_plan_parallel import sort_packing_plans_by_order_size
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
