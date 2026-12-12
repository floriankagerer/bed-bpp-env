"""
This script evaluates a packing plan, i.e., a Blender stability check is performed and the KPIs of the packing plan
are calculated.

In contrast to `script_evaluate_packing_plan.py`, the orders are evaluated in parallel. Every Blender stability check
runs in its own Blender subprocess. To this end, a pool of threads is sufficient, since every thread only waits for its
subprocess. The KPIs are calculated in a pool of processes, because the calculation is done in Python and would be
limited by the GIL in threads. The calculation for an order starts as soon as its stability check is finished. Writing
the results is done at the end.

The stability checks of the big orders, i.e., the orders with many items, are started first. They take the longest, so
the small orders can fill the workers that are free in the meantime and no worker has to wait at the end for a big order
that was started late. The order of the results in the file is not affected, it is the order of the given packing plans.
"""

import json
import logging
import os
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from time import perf_counter

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.io_utils import load_order_sequence

logger = logging.getLogger(__name__)

ARG_NAME_ORDER_PATH = "data"
ARG_NAME_PACKING_PLAN_PATH = "packing_plan"
ARG_NAME_BLENDER_BACKGROUND = "background"
ARG_NAME_RENDER_SCENE = "render"
ARG_NAME_WORKERS = "workers"

COLORS_DIR = Path(__file__).parent / "visualization" / "colors"
"""The directory that contains the colors."""

DEFAULT_NUMBER_OF_WORKERS = max(1, (os.cpu_count() or 2) - 1)
"""The default number of Blender stability checks that run at the same time. One core is left for the main process."""


def unpack_parsed_arguments(args: dict[str, Path | bool | int]) -> tuple[Path, Path, bool, bool, int]:
    """
    Unpacks the parsed arguments.

    Args:
        args (dict[str, Path | bool | int]): The arguments that are parsed.

    Returns:
        Path: The path to the file that contains the order sequence.
        Path: The path to the file that contains the packing plans.
        bool: Indicates whether Blender is run in background.
        bool: Indicates whether the scene is rendered.
        int: The number of stability checks that run in parallel.

    """
    order_sequence_path = Path(args.get(ARG_NAME_ORDER_PATH))
    packing_plans_path = Path(args.get(ARG_NAME_PACKING_PLAN_PATH))
    run_blender_in_background: bool = args.get(ARG_NAME_BLENDER_BACKGROUND)
    render_scene: bool = args.get(ARG_NAME_RENDER_SCENE)
    number_of_workers: int = args.get(ARG_NAME_WORKERS)

    return order_sequence_path, packing_plans_path, run_blender_in_background, render_scene, number_of_workers


def get_number_of_items_in_order_sequence(order_sequence: list[Order]) -> int:
    """Returns the total number of items in the given order sequence.

    Args:
        order_sequence (list[Order]): The order sequence for that the items are counted.

    Returns:
        int: The number of items in the order sequence.
    """
    count = 0
    for order in order_sequence:
        count += len(order.item_sequence)
    return count


def load_color_database_for_order_sequence(file_path: Path) -> dict[str, dict[str, str]]:
    """
    Loads the color database that is stored in the given file path.

    Args:
        file_path (Path): The path to the file.

    Returns:
        dict[str, dict[str, str]]: The color data for the order sequence.
    """
    with open(file_path) as file:
        color_db = json.load(file, parse_int=False)

    return color_db


def create_order_for_packing_plan(
    packing_plan: PackingPlan, order_data: dict[str, dict[str, str | float | int]]
) -> Order:
    """
    Creates the order for which the given packing plan was generated.

    Args:
        packing_plan (PackingPlan): The packing plan whose order is created.
        order_data (dict[str, dict[str, str | float | int]]): The raw data of all orders with the order ids as keys.

    Returns:
        Order: The order of the packing plan.
    """
    order_init_kwargs = order_data[packing_plan.id].copy()
    order_init_kwargs.update({"id": packing_plan.id})
    return Order.from_dict(order_init_kwargs)


def sort_packing_plans_by_order_size(packing_plans: list[PackingPlan], orders: dict[str, Order]) -> list[PackingPlan]:
    """
    Sorts the packing plans with respect to the number of items in their orders, beginning with the biggest order.

    Args:
        packing_plans (list[PackingPlan]): The packing plans that are sorted.
        orders (dict[str, Order]): The orders of the packing plans with the ID of the packing plan as key.

    Returns:
        list[PackingPlan]: A new list with the packing plans, orders with the same number of items keep their relative
            order.
    """
    return sorted(packing_plans, key=lambda packing_plan: len(orders[packing_plan.id].item_sequence), reverse=True)


def evaluate_packing_plan(packing_plan: PackingPlan, order: Order, evaluation_output_dir: Path) -> dict:
    """
    Calculates the KPIs of the given packing plan. This function runs in a worker process.

    Args:
        packing_plan (PackingPlan): The packing plan that is evaluated.
        order (Order): The order for that the packing plan was generated.
        evaluation_output_dir (Path): The directory that contains the results of the Blender stability checks. It is
            passed since a worker process determines its own output directory when it imports the modules.

    Returns:
        dict: The values of the KPIs of the packing plan.
    """
    from bed_bpp_env.evaluation.packing_plan_evaluator import PackingPlanEvaluator

    return PackingPlanEvaluator(evaluation_output_dir).evaluate(packing_plan, order)


# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #

if __name__ == "__main__":
    import bed_bpp_env.utils as utils
    from bed_bpp_env.evaluation import EVALOUTPUTDIR
    from bed_bpp_env.evaluation.blender.configuration import retrieve_blender_path, retrieve_blender_version
    from bed_bpp_env.evaluation.blender.stability_check import run_blender_stability_check_in_subprocess
    from bed_bpp_env.evaluation.packing_plan_evaluator import PackingPlanEvaluator
    from bed_bpp_env.io_utils import load_packing_plan_sequence
    from bed_bpp_env.utils import ENTIRECONFIG, PARSEDARGUMENTS, getPathToExampleData

    # configure the parser of the given arguments
    parser = utils.arguments_parser.addGroupToParser("EvalPackingPlan", "the arguments of the packing plan evaluation")
    parser.add_argument(
        f"--{ARG_NAME_ORDER_PATH}",
        type=str,
        default=getPathToExampleData().joinpath("5_bed-bpp.json"),
        help="Defines which data is used.",
    )
    parser.add_argument(
        f"--{ARG_NAME_PACKING_PLAN_PATH}",
        type=str,
        default=getPathToExampleData().joinpath("packing_plan_5-bed-bpp.json"),
        help="Defines the packing plan that is evaluated.",
    )
    parser.add_argument(
        "-b",
        f"--{ARG_NAME_BLENDER_BACKGROUND}",
        action="store_false",
        default=True,
        help="Indicates whether the Blender file should be opened.",
    )
    parser.add_argument(
        "-r",
        f"--{ARG_NAME_RENDER_SCENE}",
        action="store_true",
        default=False,
        help="Indicates whether the created scenes are written to disk.",
    )
    parser.add_argument(
        "-w",
        f"--{ARG_NAME_WORKERS}",
        type=int,
        default=DEFAULT_NUMBER_OF_WORKERS,
        help="Defines how many stability checks and how many KPI calculations run in parallel. Defaults to the number "
        "of CPU cores minus one.",
    )
    utils.arguments_parser.parse()
    args = PARSEDARGUMENTS
    logger.info(f"got arguments: {args}")

    order_sequence_path, packing_plans_path, run_blender_in_background, render_scene, number_of_workers = (
        unpack_parsed_arguments(args)
    )
    if number_of_workers < 1:
        raise ValueError(f"the number of workers must be at least 1, got {number_of_workers}")

    packing_plans = load_packing_plan_sequence(packing_plans_path)
    order_sequence = load_order_sequence(order_sequence_path)

    with open(order_sequence_path) as file:
        BENDATA: dict[str, dict[str, str | float | int]] = json.load(file, parse_int=False)

    number_of_items_in_order_sequence = get_number_of_items_in_order_sequence(order_sequence)
    logger.info(f"have {number_of_items_in_order_sequence} items in {order_sequence_path}")

    file_color_db = COLORS_DIR / f"colordb_{order_sequence_path.name}"
    color_database_for_order_sequence = load_color_database_for_order_sequence(file_color_db)

    packing_plan_evaluator = PackingPlanEvaluator()
    evaluation_configuration = ENTIRECONFIG["evaluation"]

    blender_path = retrieve_blender_path(evaluation_configuration)

    orders = {plan.id: create_order_for_packing_plan(plan, BENDATA) for plan in packing_plans}
    # TODO (florian): Add a check that tests whether the packing plan contains the same items as the order.

    def run_stability_check(packing_plan: PackingPlan) -> float:
        """Runs the Blender stability check of the given packing plan and returns its duration in seconds."""
        start_time = perf_counter()
        run_blender_stability_check_in_subprocess(
            blender_path=blender_path,
            order=orders[packing_plan.id],
            packing_plan=packing_plan,
            output_dir=EVALOUTPUTDIR,
            colors=color_database_for_order_sequence[packing_plan.id],
            run_blender_in_background=run_blender_in_background,
            render_scene=render_scene,
        )
        return perf_counter() - start_time

    # Start the stability checks in parallel and the calculation of the KPIs as soon as a stability check is finished
    packing_plans_by_size = sort_packing_plans_by_order_size(packing_plans, orders)
    logger.info(f"run {len(packing_plans)} evaluations with {number_of_workers} workers")
    logger.info(
        "start the stability checks in the order "
        + ", ".join(f"{plan.id} ({len(orders[plan.id].item_sequence)} items)" for plan in packing_plans_by_size)
    )
    start_time_evaluation = perf_counter()
    kpis_of_packing_plans: dict[str, dict] = {}
    failed_packing_plan_ids: list[str] = []
    with (
        ThreadPoolExecutor(max_workers=number_of_workers) as stability_check_executor,
        ProcessPoolExecutor(max_workers=number_of_workers) as kpi_executor,
    ):
        stability_check_futures = {
            stability_check_executor.submit(run_stability_check, packing_plan): packing_plan
            for packing_plan in packing_plans_by_size
        }
        kpi_futures = {}
        for future in as_completed(stability_check_futures):
            packing_plan = stability_check_futures[future]
            try:
                duration = future.result()
            except Exception:
                logger.exception(f"blender stability check of {packing_plan.id} failed")
                failed_packing_plan_ids.append(packing_plan.id)
                continue
            logger.info(f"blender stability check of {packing_plan.id} took {round(duration, 3)} seconds")
            kpi_future = kpi_executor.submit(
                evaluate_packing_plan, packing_plan, orders[packing_plan.id], EVALOUTPUTDIR
            )
            kpi_futures[kpi_future] = packing_plan
        logger.info(f"all blender stability checks took {round(perf_counter() - start_time_evaluation, 3)} seconds")

        for future in as_completed(kpi_futures):
            packing_plan = kpi_futures[future]
            try:
                kpis_of_packing_plans[packing_plan.id] = future.result()
            except Exception:
                logger.exception(f"evaluation of {packing_plan.id} failed")
                failed_packing_plan_ids.append(packing_plan.id)
    logger.info(f"complete evaluation of all orders took {round(perf_counter() - start_time_evaluation, 3)} seconds")

    # Add the KPIs in the order of the given packing plans
    for packing_plan in packing_plans:
        if packing_plan.id in kpis_of_packing_plans:
            packing_plan_evaluator.add_evaluation_kpis(kpis_of_packing_plans[packing_plan.id])

    packing_plan_evaluator.write_to_file(
        number_of_items_in_order_sequence,
        blender_version=retrieve_blender_version(blender_path),
        script_name=Path(__file__).name,
        arguments=args,
    )

    if failed_packing_plan_ids:
        logger.error(
            f"{len(failed_packing_plan_ids)} evaluations failed and are not in the results: {failed_packing_plan_ids}"
        )
        raise SystemExit(1)
