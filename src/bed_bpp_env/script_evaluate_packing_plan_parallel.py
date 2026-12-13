"""
This script evaluates a packing plan, i.e., a Blender stability check is performed and the KPIs of the packing plan
are calculated.

In contrast to `script_evaluate_packing_plan.py`, the orders are evaluated in parallel, see
`bed_bpp_env.evaluation.parallel_evaluation`. The order of the results in the file is the order of the given packing
plans.
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #

if __name__ == "__main__":
    import bed_bpp_env.utils as utils
    from bed_bpp_env.data_model.packing_plan import PackingPlan
    from bed_bpp_env.evaluation import EVALOUTPUTDIR
    from bed_bpp_env.evaluation.arguments import add_evaluation_arguments
    from bed_bpp_env.evaluation.data_model.evaluation_arguments import EvaluationArguments
    from bed_bpp_env.evaluation.blender.coloring import load_color_database
    from bed_bpp_env.evaluation.blender.configuration import retrieve_blender_path, retrieve_blender_version
    from bed_bpp_env.evaluation.blender.stability_check import run_blender_stability_check_in_subprocess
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

    packing_plan_evaluator = PackingPlanEvaluator()
    blender_path = retrieve_blender_path(ENTIRECONFIG["evaluation"])

    def run_stability_check(packing_plan: PackingPlan) -> None:
        """Runs the Blender stability check of the given packing plan."""
        run_blender_stability_check_in_subprocess(
            blender_path=blender_path,
            order=orders[packing_plan.id],
            packing_plan=packing_plan,
            output_dir=EVALOUTPUTDIR,
            colors=color_database[packing_plan.id],
            run_blender_in_background=args.run_blender_in_background,
            render_scene=args.render_scene,
        )

    # evaluate and write the results
    result = evaluate_in_parallel(packing_plans, orders, run_stability_check, EVALOUTPUTDIR, args.number_of_workers)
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
