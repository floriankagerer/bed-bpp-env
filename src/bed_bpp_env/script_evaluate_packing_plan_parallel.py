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
from contextlib import ExitStack
from functools import partial
from pathlib import Path

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan

logger = logging.getLogger(__name__)


def run_stability_check(
    packing_plan: PackingPlan,
    stability_check: Callable[..., object],
    orders: dict[str, Order],
    color_database: dict[str, dict[str, str]],
    output_dir: Path,
    render_scene: bool,
) -> None:
    """
    Runs the Blender stability check of the given packing plan.

    Args:
        packing_plan (PackingPlan): The packing plan that is checked.
        stability_check (Callable[..., object]): Runs a Blender stability check. It is called with the keyword arguments
            `order`, `packing_plan`, `output_dir`, `colors` and `render_scene`.
        orders (dict[str, Order]): The orders of the packing plans with the ID of the packing plan as key.
        color_database (dict[str, dict[str, str]]): The colors of the items with the order IDs as keys.
        output_dir (Path): The directory the output is written to.
        render_scene (bool): Indicates whether the scene is rendered.
    """
    stability_check(
        order=orders[packing_plan.id],
        packing_plan=packing_plan,
        output_dir=output_dir,
        colors=color_database[packing_plan.id],
        render_scene=render_scene,
    )


# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #

if __name__ == "__main__":
    import bed_bpp_env.utils as utils
    from bed_bpp_env.evaluation import EVALOUTPUTDIR
    from bed_bpp_env.evaluation.arguments import add_evaluation_arguments, confirm_blender_windows
    from bed_bpp_env.evaluation.blender.blender_worker import BlenderWorkerPool
    from bed_bpp_env.evaluation.blender.coloring import load_color_database
    from bed_bpp_env.evaluation.blender.configuration import retrieve_blender_path, retrieve_blender_version
    from bed_bpp_env.evaluation.blender.stability_check import run_blender_stability_check_in_subprocess
    from bed_bpp_env.evaluation.data_model.evaluation_arguments import EvaluationArguments
    from bed_bpp_env.evaluation.packing_plan_evaluator import PackingPlanEvaluator
    from bed_bpp_env.evaluation.parallel_evaluation import evaluate_in_parallel
    from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
    from bed_bpp_env.utils import ENTIRECONFIG, PARSEDARGUMENTS

    # configure and parse the given arguments
    add_evaluation_arguments(
        utils.arguments_parser.addGroupToParser("EvalPackingPlan", "the arguments of the packing plan evaluation")
    )
    utils.arguments_parser.parse()
    logger.info(f"got arguments: {PARSEDARGUMENTS}")
    args = EvaluationArguments.from_parsed(PARSEDARGUMENTS)

    # load the data
    packing_plans = load_packing_plan_sequence(args.packing_plans_path)
    orders = {order.id: order for order in load_order_sequence(args.order_sequence_path)}
    # TODO (florian): Add a check that tests whether the packing plan contains the same items as the order.
    color_database = load_color_database(args.order_sequence_path)

    number_of_items_in_order_sequence = sum(len(order.item_sequence) for order in orders.values())
    logger.info(f"have {number_of_items_in_order_sequence} items in {args.order_sequence_path}")

    blender_path = retrieve_blender_path(ENTIRECONFIG["evaluation"])

    with ExitStack() as stack:
        if args.run_blender_in_background:
            pool = stack.enter_context(
                BlenderWorkerPool(blender_path, args.number_of_workers, timeout_seconds=args.timeout_seconds)
            )
            blender_stability_check = pool.run_stability_check
        else:
            if not confirm_blender_windows(args.number_of_workers):
                logger.info("evaluation cancelled")
                raise SystemExit(0)
            blender_stability_check = partial(
                run_blender_stability_check_in_subprocess, blender_path=blender_path, run_blender_in_background=False
            )

        stability_check = partial(
            run_stability_check,
            stability_check=blender_stability_check,
            orders=orders,
            color_database=color_database,
            output_dir=EVALOUTPUTDIR,
            render_scene=args.render_scene,
        )

        # the evaluator is created right before the evaluation, since its creation marks the start of the evaluation
        packing_plan_evaluator = PackingPlanEvaluator()
        result = evaluate_in_parallel(
            packing_plans, orders, stability_check, EVALOUTPUTDIR, args.number_of_workers, retries=args.retries
        )

    if not result.kpis:
        logger.error(f"all {len(packing_plans)} evaluations failed, no results are written")
        raise SystemExit(1)

    # write the results
    for kpis in result.kpis:
        packing_plan_evaluator.add_evaluation_kpis(kpis)

    packing_plan_evaluator.write_to_file(
        number_of_items_in_order_sequence,
        blender_version=retrieve_blender_version(blender_path),
        script_name=Path(__file__).name,
        arguments=PARSEDARGUMENTS,
    )

    if result.failed_packing_plan_ids:
        logger.error(
            f"{len(result.failed_packing_plan_ids)} evaluations failed and are not in the results: "
            f"{result.failed_packing_plan_ids}"
        )
        raise SystemExit(1)
