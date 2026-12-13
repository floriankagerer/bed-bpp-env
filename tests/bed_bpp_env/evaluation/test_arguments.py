"""Tests the module `arguments` of the evaluation."""

import argparse
from pathlib import Path

import pytest

from bed_bpp_env.evaluation.arguments import DEFAULT_NUMBER_OF_WORKERS, add_evaluation_arguments
from bed_bpp_env.evaluation.data_model.evaluation_arguments import EvaluationArguments
from bed_bpp_env.utils import getPathToExampleData


def parse(*command_line: str) -> dict:
    """Parses the given command line with a parser that only has the arguments of the evaluation."""
    parser = argparse.ArgumentParser()
    add_evaluation_arguments(parser)
    return vars(parser.parse_args(list(command_line)))


def test_defaults() -> None:
    """Tests the arguments if none is given: the example data, Blender in background, no rendering."""
    args = EvaluationArguments.from_parsed(parse())

    assert args == EvaluationArguments(
        order_sequence_path=getPathToExampleData() / "5_bed-bpp.json",
        packing_plans_path=getPathToExampleData() / "packing_plan_5-bed-bpp.json",
        run_blender_in_background=True,
        render_scene=False,
        number_of_workers=DEFAULT_NUMBER_OF_WORKERS,
    )
    assert DEFAULT_NUMBER_OF_WORKERS >= 1


def test_given_arguments() -> None:
    """Tests whether the given values are used; `-b` opens Blender, i.e., it is not run in background."""
    args = EvaluationArguments.from_parsed(
        parse("--data", "orders.json", "--packing_plan", "plans.json", "-b", "-r", "-w", "3")
    )

    assert args == EvaluationArguments(
        order_sequence_path=Path("orders.json"),
        packing_plans_path=Path("plans.json"),
        run_blender_in_background=False,
        render_scene=True,
        number_of_workers=3,
    )


@pytest.mark.parametrize("number_of_workers", ["0", "-1"])
def test_invalid_number_of_workers(number_of_workers: str) -> None:
    """Tests whether less than one worker raises a `ValueError`."""
    with pytest.raises(ValueError, match="the number of workers must be at least 1"):
        EvaluationArguments.from_parsed(parse("--workers", number_of_workers))
