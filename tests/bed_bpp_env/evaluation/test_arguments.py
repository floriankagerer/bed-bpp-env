"""Tests the module `arguments` of the evaluation."""

import argparse
from pathlib import Path

import pytest

from bed_bpp_env.evaluation.arguments import (
    DEFAULT_NUMBER_OF_WORKERS,
    DEFAULT_RETRIES,
    add_evaluation_arguments,
    confirm_blender_windows,
)
from bed_bpp_env.evaluation.blender.blender_worker import DEFAULT_TIMEOUT_SECONDS
from bed_bpp_env.evaluation.data_model.evaluation_arguments import EvaluationArguments
from bed_bpp_env.utils import getPathToExampleData


def parse(*command_line: str) -> dict:
    """Parses the given command line with a parser that only has the arguments of the evaluation."""
    parser = argparse.ArgumentParser()
    add_evaluation_arguments(parser)
    return vars(parser.parse_args(list(command_line)))


class FakeAnswer:
    """Replaces `input`: it always returns the same answer and records the questions."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.questions: list[str] = []

    def __call__(self, question: str) -> str:
        self.questions.append(question)
        return self.answer


def test_defaults() -> None:
    """Tests the arguments if none is given: the example data, Blender in background, no rendering."""
    args = EvaluationArguments.from_parsed(parse())

    assert args == EvaluationArguments(
        order_sequence_path=getPathToExampleData() / "5_bed-bpp.json",
        packing_plans_path=getPathToExampleData() / "packing_plan_5-bed-bpp.json",
        run_blender_in_background=True,
        render_scene=False,
        number_of_workers=DEFAULT_NUMBER_OF_WORKERS,
        timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
        retries=DEFAULT_RETRIES,
    )
    assert DEFAULT_RETRIES == 1
    assert DEFAULT_NUMBER_OF_WORKERS >= 1


def test_given_arguments() -> None:
    """Tests whether the given values are used; `-b` opens Blender, i.e., it is not run in background."""
    args = EvaluationArguments.from_parsed(
        parse(
            "--data", "orders.json", "--packing_plan", "plans.json", "-b", "-r", "-w", "3", "--timeout", "12.5",
            "--retries", "0",
        )  # fmt: skip
    )

    assert args == EvaluationArguments(
        order_sequence_path=Path("orders.json"),
        packing_plans_path=Path("plans.json"),
        run_blender_in_background=False,
        render_scene=True,
        number_of_workers=3,
        timeout_seconds=12.5,
        retries=0,
    )


@pytest.mark.parametrize("number_of_workers", ["0", "-1"])
def test_invalid_number_of_workers(number_of_workers: str) -> None:
    """Tests whether less than one worker raises a `ValueError`."""
    with pytest.raises(ValueError, match="the number of workers must be at least 1"):
        EvaluationArguments.from_parsed(parse("--workers", number_of_workers))


@pytest.mark.parametrize("timeout", ["0", "-5"])
def test_invalid_timeout(timeout: str) -> None:
    """Tests whether a timeout that is not positive raises a `ValueError`."""
    with pytest.raises(ValueError, match="the timeout must be positive"):
        EvaluationArguments.from_parsed(parse("--timeout", timeout))


def test_invalid_number_of_retries() -> None:
    """Tests whether a negative number of retries raises a `ValueError`."""
    with pytest.raises(ValueError, match="the number of retries must not be negative"):
        EvaluationArguments.from_parsed(parse("--retries", "-1"))


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("y", True),
        ("yes", True),
        (" Y \n", True),
        ("YES", True),
        ("", False),
        ("n", False),
        ("no", False),
        ("x", False),
    ],
)
def test_confirm_blender_windows(answer: str, expected: bool, caplog: pytest.LogCaptureFixture) -> None:
    """Tests whether the evaluation continues only after "y" or "yes" and whether a warning is logged."""
    ask = FakeAnswer(answer)

    assert confirm_blender_windows(4, ask=ask) is expected
    assert ask.questions == ["Continue? [y/N] "]
    assert "up to 4 at the same time" in caplog.text
