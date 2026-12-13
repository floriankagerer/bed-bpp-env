"""Tests the functions of the script `script_evaluate_packing_plan_parallel`."""

from functools import partial
from pathlib import Path

import pytest

import bed_bpp_env.script_evaluate_packing_plan_parallel as script
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.utils import getPathToExampleData


def test_run_stability_check_uses_the_order_and_colors_of_the_packing_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests whether the order and the colors that belong to the packing plan are passed to the Blender check."""
    orders = {order.id: order for order in load_order_sequence(getPathToExampleData() / "5_bed-bpp.json")}
    packing_plans = load_packing_plan_sequence(getPathToExampleData() / "packing_plan_5-bed-bpp.json")
    color_database = {plan_id: {"color": plan_id} for plan_id in orders}
    calls = []
    monkeypatch.setattr(script, "run_blender_stability_check_in_subprocess", lambda **kwargs: calls.append(kwargs))
    stability_check = partial(
        script.run_stability_check,
        blender_path=Path("blender"),
        orders=orders,
        color_database=color_database,
        output_dir=tmp_path,
        run_blender_in_background=False,
        render_scene=True,
    )

    stability_check(packing_plans[2])

    assert calls == [
        {
            "blender_path": Path("blender"),
            "order": orders[packing_plans[2].id],
            "packing_plan": packing_plans[2],
            "output_dir": tmp_path,
            "colors": {"color": packing_plans[2].id},
            "run_blender_in_background": False,
            "render_scene": True,
        }
    ]
