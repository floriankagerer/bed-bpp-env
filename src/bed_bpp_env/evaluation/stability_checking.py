"""
This module composes the Blender stability check that the evaluation of packing plans uses: `open_stability_check`
chooses how Blender is started, and `PackingPlanChecker` makes it a check of a single packing plan.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation.blender.blender_worker import DEFAULT_TIMEOUT_SECONDS, BlenderWorkerPool
from bed_bpp_env.evaluation.blender.stability_check import StabilityCheck, run_blender_stability_check_in_subprocess


@contextmanager
def open_stability_check(
    blender_path: Path,
    run_blender_in_background: bool,
    number_of_workers: int,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> Iterator[StabilityCheck]:
    """
    Provides the Blender stability check for the duration of the `with` block.

    If Blender runs in background, the check is run by a pool of Blender instances that are kept open and that end when
    the block ends. Otherwise, every check starts a new Blender instance with a window, and there is no timeout.

    Args:
        blender_path (Path): The path to Blender.
        run_blender_in_background (bool): Indicates whether Blender is run in background.
        number_of_workers (int): The number of Blender instances in the pool. It is not used for windows.
        timeout_seconds (float): The time in seconds that a single stability check may take before its Blender instance
            is killed. It is not used for windows. Defaults to `DEFAULT_TIMEOUT_SECONDS`.

    Yields:
        StabilityCheck: The stability check.
    """
    if run_blender_in_background:
        with BlenderWorkerPool(blender_path, number_of_workers, timeout_seconds=timeout_seconds) as pool:
            yield pool.run_stability_check
    else:
        yield partial(
            run_blender_stability_check_in_subprocess, blender_path=blender_path, run_blender_in_background=False
        )


class PackingPlanChecker:
    """
    Runs the Blender stability check of a packing plan. It looks up the order and the colors of the packing plan, so it
    can be called with the packing plan only.
    """

    def __init__(
        self,
        stability_check: StabilityCheck,
        orders: dict[str, Order],
        color_database: dict[str, dict[str, str]],
        output_dir: Path,
        render_scene: bool,
    ) -> None:
        """
        Args:
            stability_check (StabilityCheck): Runs the Blender stability check.
            orders (dict[str, Order]): The orders of the packing plans with the ID of the packing plan as key.
            color_database (dict[str, dict[str, str]]): The colors of the items with the order IDs as keys.
            output_dir (Path): The directory the output is written to.
            render_scene (bool): Indicates whether the scene is rendered.
        """
        self._stability_check = stability_check
        """Runs the Blender stability check."""
        self._orders = orders
        """The orders of the packing plans with the ID of the packing plan as key."""
        self._color_database = color_database
        """The colors of the items with the order IDs as keys."""
        self._output_dir = output_dir
        """The directory the output is written to."""
        self._render_scene = render_scene
        """Indicates whether the scene is rendered."""

    def __call__(self, packing_plan: PackingPlan) -> None:
        """
        Runs the Blender stability check of the given packing plan.

        Args:
            packing_plan (PackingPlan): The packing plan that is checked.

        Raises:
            KeyError: If there is no order or no color database for the packing plan.
        """
        self._stability_check(
            order=self._orders[packing_plan.id],
            packing_plan=packing_plan,
            output_dir=self._output_dir,
            colors=self._color_database[packing_plan.id],
            render_scene=self._render_scene,
        )
