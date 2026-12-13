"""Tests the functions of the script `script_evaluate_packing_plan_parallel`."""

import pytest

from bed_bpp_env.evaluation.data_model.evaluation_arguments import EvaluationArguments
from bed_bpp_env.script_evaluate_packing_plan_parallel import confirm_blender_windows, load_data
from bed_bpp_env.utils import getPathToExampleData


class FakeAnswer:
    """Replaces `input`: it always returns the same answer and records the questions."""

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.questions: list[str] = []

    def __call__(self, question: str) -> str:
        self.questions.append(question)
        return self.answer


class EndOfInput:
    """Replaces `input` if there is nothing to read from, e.g., because the input is closed."""

    def __call__(self, question: str) -> str:
        raise EOFError


def test_load_data() -> None:
    """Tests whether the packing plans, the orders and the colors of the example data are loaded."""
    args = EvaluationArguments(
        order_sequence_path=getPathToExampleData() / "5_bed-bpp.json",
        packing_plans_path=getPathToExampleData() / "packing_plan_5-bed-bpp.json",
        run_blender_in_background=True,
        render_scene=False,
        number_of_workers=1,
        timeout_seconds=1.0,
        retries=0,
    )

    packing_plans, orders, color_database = load_data(args)

    ids = ["00100408", "00100001", "00100002", "00100003", "00100004"]
    assert [plan.id for plan in packing_plans] == ids
    assert list(orders) == ids
    assert all(order.id == order_id for order_id, order in orders.items())
    assert sorted(color_database) == sorted(ids)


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


def test_confirm_blender_windows_warns_about_the_missing_timeout(caplog: pytest.LogCaptureFixture) -> None:
    """Tests whether the warning says that there is no timeout for windows."""
    confirm_blender_windows(2, ask=FakeAnswer("n"))

    assert "no timeout" in caplog.text


def test_confirm_blender_windows_cancels_if_there_is_no_input(caplog: pytest.LogCaptureFixture) -> None:
    """Tests whether a closed input counts as "no", so that the script ends cleanly instead of with a traceback."""
    assert confirm_blender_windows(2, ask=EndOfInput()) is False
    assert "no input" in caplog.text
