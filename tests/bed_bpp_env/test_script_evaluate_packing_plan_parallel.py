"""Tests the functions of the script `script_evaluate_packing_plan_parallel`."""

from bed_bpp_env.evaluation.data_model.evaluation_arguments import EvaluationArguments
from bed_bpp_env.script_evaluate_packing_plan_parallel import load_data
from bed_bpp_env.utils import getPathToExampleData


def test_load_data() -> None:
    """Tests whether the packing plans, the orders and the colors of the example data are loaded."""
    args = EvaluationArguments(
        order_sequence_path=getPathToExampleData() / "5_bed-bpp.json",
        packing_plans_path=getPathToExampleData() / "packing_plan_5-bed-bpp.json",
        run_blender_in_background=True,
        render_scene=False,
        number_of_workers=1,
        timeout_seconds=1.0,
        retries=0,
    )

    packing_plans, orders, color_database = load_data(args)

    ids = ["00100408", "00100001", "00100002", "00100003", "00100004"]
    assert [plan.id for plan in packing_plans] == ids
    assert list(orders) == ids
    assert all(order.id == order_id for order_id, order in orders.items())
    assert sorted(color_database) == sorted(ids)

