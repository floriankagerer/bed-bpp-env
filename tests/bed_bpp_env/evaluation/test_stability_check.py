"""Tests the module `stability_check`, which runs a Blender stability check in a new Blender instance."""

import stat
import subprocess
from pathlib import Path

import pytest

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation.blender.stability_check import (
    SCENE_CREATION_SCRIPT_PATH,
    TEMPLATE_BLEND_PATH,
    _build_stability_check_cmd,
    run_blender_stability_check_in_subprocess,
)
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.utils import getPathToExampleData


@pytest.fixture(scope="module")
def order() -> Order:
    """The first order of `5_bed-bpp.json`."""
    return load_order_sequence(getPathToExampleData() / "5_bed-bpp.json")[0]


@pytest.fixture(scope="module")
def packing_plan(order: Order) -> PackingPlan:
    """The packing plan of the first order of `packing_plan_5-bed-bpp.json`."""
    packing_plans = load_packing_plan_sequence(getPathToExampleData() / "packing_plan_5-bed-bpp.json")
    return next(plan for plan in packing_plans if plan.id == order.id)


def fake_blender(directory: Path, exit_code: int) -> Path:
    """Creates an executable that replaces Blender and ends with the given exit code."""
    executable = directory / "blender"
    executable.write_text(f"#!/bin/sh\nexit {exit_code}\n")
    executable.chmod(executable.stat().st_mode | stat.S_IEXEC)
    return executable


def build_cmd(order: Order, packing_plan: PackingPlan, output_dir: Path, run_blender_in_background: bool) -> list[str]:
    """Builds the command of a stability check with fixed paths."""
    return _build_stability_check_cmd(
        blender_path=Path("blender"),
        blender_template=TEMPLATE_BLEND_PATH,
        scene_generation_script=SCENE_CREATION_SCRIPT_PATH,
        order=order,
        packing_plan=packing_plan,
        output_dir=output_dir,
        colors={},
        run_blender_in_background=run_blender_in_background,
    )


def test_command_makes_blender_report_errors_of_the_script(
    order: Order, packing_plan: PackingPlan, tmp_path: Path
) -> None:
    """Tests whether Blender ends with an exit code if the scene script fails. The flag must precede the script."""
    cmd = build_cmd(order, packing_plan, tmp_path, run_blender_in_background=True)

    position = cmd.index("--python-exit-code")
    assert cmd[position + 1] == "1"
    assert position < cmd.index("--python")


def test_command_runs_blender_in_background_only_if_requested(
    order: Order, packing_plan: PackingPlan, tmp_path: Path
) -> None:
    """Tests whether `-b` is the first argument of Blender in background mode and missing otherwise."""
    assert build_cmd(order, packing_plan, tmp_path, run_blender_in_background=True)[1] == "-b"
    assert "-b" not in build_cmd(order, packing_plan, tmp_path, run_blender_in_background=False)


def test_run_stability_check_succeeds_if_blender_succeeds(
    order: Order, packing_plan: PackingPlan, tmp_path: Path
) -> None:
    """Tests whether nothing is raised if Blender ends with exit code 0."""
    run_blender_stability_check_in_subprocess(fake_blender(tmp_path, 0), order, packing_plan, tmp_path, colors={})


def test_run_stability_check_raises_if_blender_fails(order: Order, packing_plan: PackingPlan, tmp_path: Path) -> None:
    """Tests whether a crash or a failing scene script is not hidden, so that it can be retried."""
    with pytest.raises(subprocess.CalledProcessError):
        run_blender_stability_check_in_subprocess(fake_blender(tmp_path, 1), order, packing_plan, tmp_path, colors={})
