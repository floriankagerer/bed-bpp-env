"""Tests the module `stability_checking`: the choice of the Blender stability check and its use for packing plans."""

from pathlib import Path

import pytest

import bed_bpp_env.evaluation.stability_checking as stability_checking
from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation.stability_checking import PackingPlanChecker, open_stability_check
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.utils import getPathToExampleData


@pytest.fixture(scope="module")
def orders() -> dict[str, Order]:
    """The orders of `5_bed-bpp.json` with their IDs as keys."""
    return {order.id: order for order in load_order_sequence(getPathToExampleData() / "5_bed-bpp.json")}


@pytest.fixture(scope="module")
def packing_plans() -> list[PackingPlan]:
    """The packing plans of `packing_plan_5-bed-bpp.json`."""
    return load_packing_plan_sequence(getPathToExampleData() / "packing_plan_5-bed-bpp.json")


class FakePool:
    """Replaces `BlenderWorkerPool`: it records its arguments and whether it was closed."""

    instances: list["FakePool"] = []

    def __init__(self, blender_path: Path, number_of_workers: int, timeout_seconds: float) -> None:
        self.arguments = (blender_path, number_of_workers, timeout_seconds)
        self.closed = False
        FakePool.instances.append(self)

    def run_stability_check(self, **kwargs: object) -> None:
        """Replaces the check of the pool."""

    def __enter__(self) -> "FakePool":
        return self

    def __exit__(self, *exception_information: object) -> None:
        self.closed = True


@pytest.fixture
def fake_pool(monkeypatch: pytest.MonkeyPatch) -> type[FakePool]:
    """Replaces the pool of Blender instances in the module under test."""
    FakePool.instances = []
    monkeypatch.setattr(stability_checking, "BlenderWorkerPool", FakePool)
    return FakePool


def test_open_stability_check_in_background_uses_a_pool_that_is_closed_afterwards(fake_pool: type[FakePool]) -> None:
    """Tests whether the check of a pool with the given settings is provided, and the pool ends with the block."""
    with open_stability_check(Path("blender"), True, number_of_workers=3, timeout_seconds=7.5) as stability_check:
        (pool,) = fake_pool.instances
        assert pool.arguments == (Path("blender"), 3, 7.5)
        assert stability_check == pool.run_stability_check
        assert not pool.closed

    assert pool.closed


def test_open_stability_check_closes_the_pool_if_the_block_fails(fake_pool: type[FakePool]) -> None:
    """Tests whether the Blender instances end even if an error is raised in the block."""
    with pytest.raises(RuntimeError, match="boom"):
        with open_stability_check(Path("blender"), True, number_of_workers=2):
            raise RuntimeError("boom")

    assert fake_pool.instances[0].closed


def test_open_stability_check_with_windows_starts_a_new_blender_per_check(
    fake_pool: type[FakePool], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests whether no pool is created for windows, and the check starts Blender with a window every time."""
    calls = []
    monkeypatch.setattr(stability_checking, "run_blender_stability_check_in_subprocess", lambda **kw: calls.append(kw))

    with open_stability_check(Path("blender"), False, number_of_workers=3) as stability_check:
        stability_check(order="order", packing_plan="plan", output_dir=Path("out"), colors={}, render_scene=True)

    assert fake_pool.instances == []
    assert calls == [
        {
            "blender_path": Path("blender"),
            "run_blender_in_background": False,
            "order": "order",
            "packing_plan": "plan",
            "output_dir": Path("out"),
            "colors": {},
            "render_scene": True,
        }
    ]


def test_packing_plan_checker_uses_the_order_and_colors_of_the_packing_plan(
    tmp_path: Path, orders: dict[str, Order], packing_plans: list[PackingPlan]
) -> None:
    """Tests whether the order and the colors that belong to the packing plan are passed to the Blender check."""
    color_database = {plan_id: {"color": plan_id} for plan_id in orders}
    calls = []
    checker = PackingPlanChecker(lambda **kwargs: calls.append(kwargs), orders, color_database, tmp_path, True)

    checker(packing_plans[2])

    assert calls == [
        {
            "order": orders[packing_plans[2].id],
            "packing_plan": packing_plans[2],
            "output_dir": tmp_path,
            "colors": {"color": packing_plans[2].id},
            "render_scene": True,
        }
    ]


def test_packing_plan_checker_raises_for_unknown_packing_plan(
    tmp_path: Path, orders: dict[str, Order], packing_plans: list[PackingPlan]
) -> None:
    """Tests whether a packing plan without order is not silently checked with another one."""
    checker = PackingPlanChecker(lambda **kwargs: None, {}, {}, tmp_path, False)

    with pytest.raises(KeyError):
        checker(packing_plans[0])
