"""
This script evaluates a packing plan, i.e., a Blender stability check is performed and the KPIs of the packing plan
are calculated.

In contrast to `script_evaluate_packing_plan.py`, the orders are evaluated in parallel, see
`bed_bpp_env.evaluation.parallel_evaluation`. The order of the results in the file is the order of the given packing
plans.

If Blender runs in background, which is the default, the Blender instances are kept open and run one stability check
after the other, see `bed_bpp_env.evaluation.blender.blender_worker`. If Blender is opened with a window (`-b`), every
packing plan gets its own Blender instance, as before, and the script asks whether to continue.
"""

import logging
from collections.abc import Callable
from pathlib import Path

import bed_bpp_env.utils as utils
from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation import EVALOUTPUTDIR
from bed_bpp_env.evaluation.arguments import add_evaluation_arguments
from bed_bpp_env.evaluation.blender.coloring import load_color_database
from bed_bpp_env.evaluation.blender.configuration import retrieve_blender_path, retrieve_blender_version
from bed_bpp_env.evaluation.data_model.evaluation_arguments import EvaluationArguments
from bed_bpp_env.evaluation.data_model.parallel_evaluation_result import ParallelEvaluationResult
from bed_bpp_env.evaluation.packing_plan_evaluator import PackingPlanEvaluator
from bed_bpp_env.evaluation.parallel_evaluation import evaluate_in_parallel
from bed_bpp_env.evaluation.stability_checking import PackingPlanChecker, open_stability_check
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.utils import ENTIRECONFIG, PARSEDARGUMENTS

logger = logging.getLogger(__name__)


def parse_arguments() -> EvaluationArguments:
    """Parses the command line arguments of the script."""
    add_evaluation_arguments(
        utils.arguments_parser.addGroupToParser("EvalPackingPlan", "the arguments of the packing plan evaluation")
    )
    utils.arguments_parser.parse()
    logger.info(f"got arguments: {PARSEDARGUMENTS}")
    return EvaluationArguments.from_parsed(PARSEDARGUMENTS)


def load_data(args: EvaluationArguments) -> tuple[list[PackingPlan], dict[str, Order], dict[str, dict[str, str]]]:
    """
    Loads the packing plans, the orders and the colors of the items that are evaluated.

    Args:
        args (EvaluationArguments): The arguments of the evaluation.

    Returns:
        list[PackingPlan]: The packing plans in the order of the file.
        dict[str, Order]: The orders with the ID of the order as key.
        dict[str, dict[str, str]]: The colors of the items with the order IDs as keys.
    """
    packing_plans = load_packing_plan_sequence(args.packing_plans_path)
    orders = {order.id: order for order in load_order_sequence(args.order_sequence_path)}
    # TODO (florian): Add a check that tests whether the packing plan contains the same items as the order.
    color_database = load_color_database(args.order_sequence_path)
    return packing_plans, orders, color_database


def confirm_blender_windows(number_of_workers: int, ask: Callable[[str], str] = input) -> bool:
    """
    Warns that Blender is not run in background and asks whether to continue. In this case, a new Blender instance with
    a window is opened for every packing plan, instead of keeping Blender instances open in background.

    Args:
        number_of_workers (int): The number of stability checks that run in parallel, i.e., of open Blender windows.
        ask (Callable[[str], str]): Asks the user and returns the answer. Defaults to `input`.

    Returns:
        bool: `True` if the user answers with "y" or "yes", ignoring the case. `False` for every other answer and if
            there is no way to answer, i.e., the input is closed.
    """
    logger.warning(
        "Blender is not run in background: a new Blender instance with a window is opened for every packing plan, up "
        f"to {number_of_workers} at the same time. This is slower than running Blender in background, and there is no "
        "timeout, so a Blender instance that hangs blocks its place until its window is closed."
    )
    try:
        answer = ask("Continue? [y/N] ")
    except EOFError:
        logger.warning("there is no input to answer the question")
        return False
    return answer.strip().lower() in ("y", "yes")


def write_results(
    packing_plan_evaluator: PackingPlanEvaluator,
    result: ParallelEvaluationResult,
    number_of_items: int,
    blender_version: str,
) -> None:
    """
    Writes the KPIs of the evaluated packing plans to the evaluation file.

    Args:
        packing_plan_evaluator (PackingPlanEvaluator): The evaluator that writes the file.
        result (ParallelEvaluationResult): The result of the evaluation.
        number_of_items (int): The total number of items in all orders.
        blender_version (str): The version of Blender that ran the stability checks.
    """
    for kpis in result.kpis:
        packing_plan_evaluator.add_evaluation_kpis(kpis)

    packing_plan_evaluator.write_to_file(
        number_of_items,
        blender_version=blender_version,
        script_name=Path(__file__).name,
        arguments=PARSEDARGUMENTS,
    )


def main() -> None:
    """Evaluates the packing plans in parallel and writes the results."""
    args = parse_arguments()
    packing_plans, orders, color_database = load_data(args)

    number_of_items_in_order_sequence = sum(len(order.item_sequence) for order in orders.values())
    logger.info(f"have {number_of_items_in_order_sequence} items in {args.order_sequence_path}")

    blender_path = retrieve_blender_path(ENTIRECONFIG["evaluation"])
    if not args.run_blender_in_background and not confirm_blender_windows(args.number_of_workers):
        logger.info("evaluation cancelled")
        raise SystemExit(0)

    with open_stability_check(
        blender_path, args.run_blender_in_background, args.number_of_workers, args.timeout_seconds
    ) as stability_check:
        checker = PackingPlanChecker(stability_check, orders, color_database, EVALOUTPUTDIR, args.render_scene)
        # the evaluator is created right before the evaluation, since its creation marks the start of the evaluation
        packing_plan_evaluator = PackingPlanEvaluator()
        result = evaluate_in_parallel(
            packing_plans, orders, checker, EVALOUTPUTDIR, args.number_of_workers, retries=args.retries
        )

    if not result.kpis:
        logger.error(f"all {len(packing_plans)} evaluations failed, no results are written")
        raise SystemExit(1)

    write_results(
        packing_plan_evaluator, result, number_of_items_in_order_sequence, retrieve_blender_version(blender_path)
    )

    if result.failed_packing_plan_ids:
        logger.error(
            f"{len(result.failed_packing_plan_ids)} evaluations failed and are not in the results: "
            f"{result.failed_packing_plan_ids}"
        )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
