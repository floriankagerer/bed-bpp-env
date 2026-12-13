"""
This module evaluates packing plans in parallel.

Every Blender stability check runs in its own Blender subprocess. To this end, a pool of threads is sufficient, since
every thread only waits for its subprocess. The KPIs are calculated in a pool of processes, because the calculation is
done in Python and would be limited by the GIL in threads. The calculation for an order starts as soon as its stability
check is finished.

The stability checks of the big orders, i.e., the orders with many items, are started first. They take the longest, so
the small orders can fill the workers that are free in the meantime and no worker has to wait at the end for a big order
that was started late. Failed stability checks can be run again at the end.
"""

import logging
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from time import perf_counter

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation.data_model.parallel_evaluation_result import ParallelEvaluationResult
from bed_bpp_env.evaluation.packing_plan_evaluator import PackingPlanEvaluator

logger = logging.getLogger(__name__)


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


def run_timed_stability_check(run_stability_check: Callable[[PackingPlan], None], packing_plan: PackingPlan) -> float:
    """
    Runs the stability check of the given packing plan and measures its duration.

    Args:
        run_stability_check (Callable[[PackingPlan], None]): Runs the stability check of a packing plan.
        packing_plan (PackingPlan): The packing plan that is checked.

    Returns:
        float: The duration of the stability check in seconds.
    """
    start_time = perf_counter()
    run_stability_check(packing_plan)
    return perf_counter() - start_time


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
    return PackingPlanEvaluator(evaluation_output_dir).evaluate(packing_plan, order)


def _run_stability_check_round(
    packing_plans: list[PackingPlan],
    orders: dict[str, Order],
    run_stability_check: Callable[[PackingPlan], None],
    evaluation_output_dir: Path,
    stability_check_executor: ThreadPoolExecutor,
    kpi_executor: ProcessPoolExecutor,
) -> tuple[dict[Future, PackingPlan], list[PackingPlan]]:
    """
    Runs the stability checks of the given packing plans in parallel, beginning with the biggest orders. The calculation
    of the KPIs of a packing plan is submitted as soon as its stability check is finished.

    Args:
        packing_plans (list[PackingPlan]): The packing plans whose stability is checked.
        orders (dict[str, Order]): The orders of the packing plans with the ID of the packing plan as key.
        run_stability_check (Callable[[PackingPlan], None]): Runs the stability check of a packing plan.
        evaluation_output_dir (Path): The directory that contains the results of the stability checks.
        stability_check_executor (ThreadPoolExecutor): Runs the stability checks.
        kpi_executor (ProcessPoolExecutor): Calculates the KPIs.

    Returns:
        dict[Future, PackingPlan]: The calculations of the KPIs of the packing plans whose stability check succeeded,
            with the packing plan of each calculation as value.
        list[PackingPlan]: The packing plans whose stability check failed.
    """
    packing_plans_by_size = sort_packing_plans_by_order_size(packing_plans, orders)
    logger.info(
        "start the stability checks in the order "
        + ", ".join(f"{plan.id} ({len(orders[plan.id].item_sequence)} items)" for plan in packing_plans_by_size)
    )

    stability_check_futures = {
        stability_check_executor.submit(run_timed_stability_check, run_stability_check, packing_plan): packing_plan
        for packing_plan in packing_plans_by_size
    }
    kpi_futures: dict[Future, PackingPlan] = {}
    failed_packing_plans: list[PackingPlan] = []
    for future in as_completed(stability_check_futures):
        packing_plan = stability_check_futures[future]
        try:
            duration = future.result()
        except Exception:
            logger.exception(f"blender stability check of {packing_plan.id} failed")
            failed_packing_plans.append(packing_plan)
            continue
        logger.info(f"blender stability check of {packing_plan.id} took {round(duration, 3)} seconds")
        kpi_future = kpi_executor.submit(
            evaluate_packing_plan, packing_plan, orders[packing_plan.id], evaluation_output_dir
        )
        kpi_futures[kpi_future] = packing_plan
    return kpi_futures, failed_packing_plans


def _collect_kpis(kpi_futures: dict[Future, PackingPlan]) -> tuple[dict[str, dict], list[str]]:
    """
    Waits for the calculations of the KPIs.

    Args:
        kpi_futures (dict[Future, PackingPlan]): The calculations of the KPIs, with the packing plan of each calculation
            as value.

    Returns:
        dict[str, dict]: The KPIs with the ID of the packing plan as key.
        list[str]: The IDs of the packing plans whose calculation of the KPIs failed.
    """
    kpis_of_packing_plans: dict[str, dict] = {}
    failed_packing_plan_ids: list[str] = []
    for future in as_completed(kpi_futures):
        packing_plan = kpi_futures[future]
        try:
            kpis_of_packing_plans[packing_plan.id] = future.result()
        except Exception:
            logger.exception(f"evaluation of {packing_plan.id} failed")
            failed_packing_plan_ids.append(packing_plan.id)
    return kpis_of_packing_plans, failed_packing_plan_ids


def evaluate_in_parallel(
    packing_plans: list[PackingPlan],
    orders: dict[str, Order],
    run_stability_check: Callable[[PackingPlan], None],
    evaluation_output_dir: Path,
    number_of_workers: int,
    retries: int,
) -> ParallelEvaluationResult:
    """
    Runs the stability checks of the packing plans in parallel, beginning with the biggest orders, and calculates the
    KPIs of a packing plan as soon as its stability check is finished.

    If stability checks fail, e.g., because Blender crashed or took too long, they are run again at the end: after all
    stability checks of a round are finished, the failed ones are run in a new round, again beginning with the biggest
    orders. A failed KPI calculation is not repeated, since it fails the same way every time.

    Args:
        packing_plans (list[PackingPlan]): The packing plans that are evaluated.
        orders (dict[str, Order]): The orders of the packing plans with the ID of the packing plan as key.
        run_stability_check (Callable[[PackingPlan], None]): Runs the stability check of a packing plan and writes its
            result to the file `stability.txt` in `evaluation_output_dir`. It is called in a thread.
        evaluation_output_dir (Path): The directory that contains the results of the stability checks.
        number_of_workers (int): The number of stability checks and KPI calculations that run in parallel.
        retries (int): How often a failed stability check is run again. 0 means that no stability check is repeated.

    Returns:
        ParallelEvaluationResult: The KPIs of the packing plans, the IDs of the packing plans that still failed after
            all retries, and the start time and the duration of the evaluation.
    """
    logger.info(f"run {len(packing_plans)} evaluations with {number_of_workers} workers and {retries} retries")

    start_time = datetime.now()
    start_time_evaluation = perf_counter()
    kpi_futures: dict[Future, PackingPlan] = {}
    pending_packing_plans = packing_plans
    with (
        ThreadPoolExecutor(max_workers=number_of_workers) as stability_check_executor,
        ProcessPoolExecutor(max_workers=number_of_workers) as kpi_executor,
    ):
        for round_index in range(retries + 1):
            if round_index > 0:
                logger.warning(
                    f"retry {len(pending_packing_plans)} failed stability checks (retry {round_index} of {retries})"
                )
            round_kpi_futures, pending_packing_plans = _run_stability_check_round(
                pending_packing_plans,
                orders,
                run_stability_check,
                evaluation_output_dir,
                stability_check_executor,
                kpi_executor,
            )
            kpi_futures.update(round_kpi_futures)
            if not pending_packing_plans:
                break
        logger.info(f"all blender stability checks took {round(perf_counter() - start_time_evaluation, 3)} seconds")

        kpis_of_packing_plans, failed_kpi_packing_plan_ids = _collect_kpis(kpi_futures)
    duration_seconds = perf_counter() - start_time_evaluation
    logger.info(f"complete evaluation of all orders took {round(duration_seconds, 3)} seconds")

    kpis_in_order_of_packing_plans = [
        kpis_of_packing_plans[packing_plan.id]
        for packing_plan in packing_plans
        if packing_plan.id in kpis_of_packing_plans
    ]
    # the stability checks of the packing plans that are still pending after all retries failed
    failed_packing_plan_ids = [plan.id for plan in pending_packing_plans] + failed_kpi_packing_plan_ids
    return ParallelEvaluationResult(
        kpis_in_order_of_packing_plans, failed_packing_plan_ids, start_time, duration_seconds
    )
