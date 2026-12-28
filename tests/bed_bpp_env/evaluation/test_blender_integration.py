"""
Tests the stability check with a real Blender: the check in a long-running Blender instance, which is the worker pool,
and the check that starts a new Blender instance must give the same results. These tests are skipped if Blender is not
installed, and they can be left out with `pytest -m "not blender"`.
"""

import ast
import dataclasses
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation.blender.blender_worker import BlenderWorkerError, BlenderWorkerPool
from bed_bpp_env.evaluation.blender.coloring import load_color_database
from bed_bpp_env.evaluation.blender.configuration import retrieve_blender_path
from bed_bpp_env.evaluation.blender.stability_check import run_blender_stability_check_in_subprocess
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.utils import ENTIRECONFIG, getPathToExampleData

ORDER_IDS = ["00100408", "00100003"]
"""The two smallest orders of `5_bed-bpp.json`, so that the tests are fast. The second one is run in the Blender
instance that already ran the first one, which shows whether an instance keeps something from the previous order."""

SOURCE_DIR = Path(__file__).parents[3] / "src"
"""The directory that contains the package `bed_bpp_env`."""


def find_blender() -> Path | None:
    """Returns the path to Blender, or `None` if Blender is not installed at the configured or the default path."""
    try:
        blender_path = retrieve_blender_path(ENTIRECONFIG["evaluation"])
    except (ValueError, FileNotFoundError):
        return None
    return blender_path if blender_path.exists() else None


pytestmark = [
    pytest.mark.blender,
    pytest.mark.skipif(find_blender() is None, reason="Blender is not installed"),
]


@pytest.fixture(scope="module", autouse=True)
def source_dir_for_blender() -> Iterator[None]:
    """
    Makes the package importable in Blender. The setting `pythonpath` of pytest only applies to the test process, so
    Blender, which is started with `--python-use-system-env`, needs the source directory in `PYTHONPATH`.
    """
    paths = [str(SOURCE_DIR), os.environ.get("PYTHONPATH", "")]
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("PYTHONPATH", os.pathsep.join(path for path in paths if path))
        yield


@pytest.fixture(scope="module")
def blender_path() -> Path:
    """The path to the installed Blender."""
    return find_blender()


@pytest.fixture(scope="module")
def orders() -> list[Order]:
    """The two orders that are used by the tests."""
    order_sequence = {order.id: order for order in load_order_sequence(getPathToExampleData() / "5_bed-bpp.json")}
    return [order_sequence[order_id] for order_id in ORDER_IDS]


@pytest.fixture(scope="module")
def packing_plans(orders: list[Order]) -> list[PackingPlan]:
    """The packing plans of the two orders."""
    packing_plan_sequence = {
        plan.id: plan for plan in load_packing_plan_sequence(getPathToExampleData() / "packing_plan_5-bed-bpp.json")
    }
    return [packing_plan_sequence[order.id] for order in orders]


@pytest.fixture(scope="module")
def color_database() -> dict[str, dict[str, str]]:
    """The colors of the items of all orders."""
    return load_color_database(getPathToExampleData() / "5_bed-bpp.json")


def read_movements(output_dir: Path) -> dict[str, dict[str, float]]:
    """Reads `stability.txt` of the output directory, i.e., the movements of the items with the order ID as key."""
    movements = {}
    for line in (output_dir / "stability.txt").read_text().splitlines():
        order_id, values = line.split(":", maxsplit=1)
        movements[order_id] = ast.literal_eval(values)
    return movements


def test_orders_in_a_reused_instance_give_the_same_movements_as_in_new_instances(
    blender_path: Path,
    tmp_path: Path,
    orders: list[Order],
    packing_plans: list[PackingPlan],
    color_database: dict[str, dict[str, str]],
) -> None:
    """
    Tests whether the movements of two orders that run one after the other in one Blender instance are the movements
    that a new Blender instance finds for each order.
    """
    pool_dir = tmp_path / "pool"
    new_instance_dir = tmp_path / "new_instance"
    pool_dir.mkdir()
    new_instance_dir.mkdir()

    returned_movements = {}
    with BlenderWorkerPool(blender_path, number_of_workers=1) as pool:
        for order, packing_plan in zip(orders, packing_plans, strict=True):
            returned_movements[order.id] = pool.run_stability_check(
                order=order,
                packing_plan=packing_plan,
                output_dir=pool_dir,
                colors=color_database[order.id],
                render_scene=False,
            )
    for order, packing_plan in zip(orders, packing_plans, strict=True):
        run_blender_stability_check_in_subprocess(
            blender_path, order, packing_plan, new_instance_dir, color_database[order.id]
        )

    movements_of_pool = read_movements(pool_dir)
    movements_of_new_instances = read_movements(new_instance_dir)
    assert list(movements_of_pool) == list(movements_of_new_instances) == ORDER_IDS
    for order_id in ORDER_IDS:
        assert movements_of_pool[order_id] == pytest.approx(movements_of_new_instances[order_id], rel=1e-9)
        assert returned_movements[order_id] == pytest.approx(movements_of_pool[order_id], rel=1e-9)
        assert movements_of_pool[order_id]["max_z-movements/m"] > 0


def test_the_pool_survives_an_error_in_the_scene(
    blender_path: Path,
    tmp_path: Path,
    orders: list[Order],
    packing_plans: list[PackingPlan],
    color_database: dict[str, dict[str, str]],
) -> None:
    """Tests whether an unknown target is reported from inside Blender, and the same instance runs the next check."""
    order, packing_plan = orders[0], packing_plans[0]
    order_with_unknown_target = dataclasses.replace(
        order, properties=dataclasses.replace(order.properties, target="unknown-target")
    )

    with BlenderWorkerPool(blender_path, number_of_workers=1) as pool:
        with pytest.raises(BlenderWorkerError, match="unknown-target"):
            pool.run_stability_check(order_with_unknown_target, packing_plan, tmp_path, color_database[order.id])
        movements = pool.run_stability_check(order, packing_plan, tmp_path, color_database[order.id])

    assert movements["max_z-movements/m"] > 0
    assert list(read_movements(tmp_path)) == [order.id]
