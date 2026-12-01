"""
Tests the module `packing_plan_evaluator`.

The tests use the orders in `5_bed-bpp.json` and the packing plans in `packing_plan_5-bed-bpp.json`. The results of the
Blender stability checks are replaced by a `stability.txt` that is written in a temporary folder, so Blender is not
needed.
"""

import dataclasses
import platform
import re
import subprocess
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

import bed_bpp_env.evaluation.packing_plan_evaluator as evaluator_module
from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation import EVALOUTPUTDIR
from bed_bpp_env.evaluation.packing_plan_evaluator import (
    FIRST_COLUMN_PADDING,
    STABILITY_Z_THRESHOLD,
    START_TIME_FORMAT,
    UNKNOWN,
    PackingPlanEvaluator,
    get_commit_of_evaluator,
    get_github_url_of_evaluator,
)
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.utils import getPathToExampleData

STABLE_Z_MOVEMENT = 0.001
"""A movement in z-direction in meters that counts as stable."""
UNSTABLE_Z_MOVEMENT = 0.5
"""A movement in z-direction in meters that counts as unstable."""

EXPECTED_KPIS = {
    "00100408": {
        "kpi_1": 0.0,
        "kpi_2": 0.4692384112220206,
        "kpi_3": 2.755,
        "kpi_4": 0.8467289901841504,
        "kpi_5": 0.21739130434782608,
        "kpi_6": 1,
        "eval_score_pal_ratio": 0.8461538461538461,
        "eval_score_height": 1.919,
        "eval_score_absolute_n_stable_pal_items": 22,
    },
    "00100001": {
        "kpi_1": 0.045454545454545456,
        "kpi_2": 0.4613533532384015,
        "kpi_3": 3.11,
        "kpi_4": 0.7031097157219608,
        "kpi_5": 0.1794871794871795,
        "kpi_6": 1,
        "eval_score_pal_ratio": 0.6136363636363636,
        "eval_score_height": 1.899,
        "eval_score_absolute_n_stable_pal_items": 27,
    },
    "00100002": {
        "kpi_1": 0.10526315789473684,
        "kpi_2": 0.39637863196125905,
        "kpi_3": 3.54,
        "kpi_4": 0.7616245319184249,
        "kpi_5": 0.03125,
        "kpi_6": 1,
        "eval_score_pal_ratio": 0.6578947368421053,
        "eval_score_height": 1.969,
        "eval_score_absolute_n_stable_pal_items": 25,
    },
    "00100003": {
        "kpi_1": 0.14705882352941177,
        "kpi_2": 0.4236357142857143,
        "kpi_3": 3.5,
        "kpi_4": 0.7946829091214043,
        "kpi_5": 0.07692307692307693,
        "kpi_6": 1,
        "eval_score_pal_ratio": 0.5588235294117647,
        "eval_score_height": 1.839,
        "eval_score_absolute_n_stable_pal_items": 19,
    },
    "00100004": {
        "kpi_1": 0.0,
        "kpi_2": 0.42651982060185184,
        "kpi_3": 2.88,
        "kpi_4": 0.7429442319948928,
        "kpi_5": 0.06,
        "kpi_6": 1,
        "eval_score_pal_ratio": 0.896551724137931,
        "eval_score_height": 1.999,
        "eval_score_absolute_n_stable_pal_items": 52,
    },
}
"""The KPIs of the example packing plans if all of them are stable. They are the results of the evaluator before it was
refactored."""

KPI_KEYS_THAT_DEPEND_ON_STABILITY = ("kpi_6", "eval_score_pal_ratio", "eval_score_absolute_n_stable_pal_items")
"""The keys of the KPIs that are 0 for an unstable pile."""

NUMBER_OF_ITEMS_IN_ORDERS = 200
"""The total number of items in all orders of `5_bed-bpp.json`."""

GIT_ERRORS = [FileNotFoundError("git"), subprocess.CalledProcessError(128, "git")]
GIT_ERROR_IDS = ["no git", "no repository"]


def _write_stability_file(directory: Path, z_movements: dict[str, float]) -> None:
    """Writes a `stability.txt` in the format of the Blender stability check, with one line per order."""
    lines = [
        f"{order_id}:{{'mean_z-movements/m': 0.0, 'max_z-movements/m': {z_movement}}}\n"
        for order_id, z_movement in z_movements.items()
    ]
    directory.joinpath("stability.txt").write_text("".join(lines))


def evaluate_all(
    evaluator: PackingPlanEvaluator, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> list[dict]:
    """Evaluates all packing plans with the given evaluator."""
    return [evaluator.evaluate(packing_plan, orders[order_id]) for order_id, packing_plan in packing_plans.items()]


@pytest.fixture(scope="module")
def orders() -> dict[str, Order]:
    """The orders of `5_bed-bpp.json` with their IDs as keys."""
    order_sequence = load_order_sequence(getPathToExampleData() / "5_bed-bpp.json")
    return {order.id: order for order in order_sequence}


@pytest.fixture(scope="module")
def packing_plans() -> dict[str, PackingPlan]:
    """The packing plans of `packing_plan_5-bed-bpp.json` with their IDs as keys."""
    packing_plan_sequence = load_packing_plan_sequence(getPathToExampleData() / "packing_plan_5-bed-bpp.json")
    return {packing_plan.id: packing_plan for packing_plan in packing_plan_sequence}


@pytest.fixture
def stable_evaluator(tmp_path: Path, orders: dict[str, Order]) -> PackingPlanEvaluator:
    """An evaluator for which the Blender stability check found every order stable."""
    _write_stability_file(tmp_path, dict.fromkeys(orders, STABLE_Z_MOVEMENT))
    return PackingPlanEvaluator(tmp_path)


def test_default_evaluation_output_dir() -> None:
    """Tests whether the evaluator reads the stability file of the current run if no folder is given."""
    assert PackingPlanEvaluator()._evaluation_output_dir == EVALOUTPUTDIR


@pytest.mark.parametrize("order_id", list(EXPECTED_KPIS))
def test_evaluate_stable_packing_plans(
    order_id: str,
    stable_evaluator: PackingPlanEvaluator,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests whether all KPIs of the example packing plans have the expected values."""
    kpis = stable_evaluator.evaluate(packing_plans[order_id], orders[order_id])

    assert kpis == pytest.approx({"order_id": order_id, **EXPECTED_KPIS[order_id]})


def test_evaluate_returns_the_kpi_columns_in_order(
    stable_evaluator: PackingPlanEvaluator, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """Tests the names and the order of the keys: the ID of the order, `kpi_1` to `kpi_6` and the three scores."""
    kpis = stable_evaluator.evaluate(packing_plans["00100408"], orders["00100408"])

    assert list(kpis) == [
        "order_id",
        "kpi_1",
        "kpi_2",
        "kpi_3",
        "kpi_4",
        "kpi_5",
        "kpi_6",
        "eval_score_pal_ratio",
        "eval_score_height",
        "eval_score_absolute_n_stable_pal_items",
    ]


def test_evaluate_unstable_packing_plan(
    tmp_path: Path, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """Tests whether an unstable pile sets the stability-dependent KPIs to 0 and leaves the other KPIs unchanged."""
    order_id = "00100001"
    _write_stability_file(tmp_path, {order_id: UNSTABLE_Z_MOVEMENT})

    kpis = PackingPlanEvaluator(tmp_path).evaluate(packing_plans[order_id], orders[order_id])

    expected = {"order_id": order_id, **EXPECTED_KPIS[order_id]}
    expected.update(dict.fromkeys(KPI_KEYS_THAT_DEPEND_ON_STABILITY, 0))
    assert kpis == pytest.approx(expected)


def test_evaluate_uses_the_last_stability_line_of_an_order(
    tmp_path: Path, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """Tests whether the last line of an order in the stability file is used, e.g., after the check was repeated."""
    order_id = "00100408"
    lines = [
        f"{order_id}:{{'max_z-movements/m': {UNSTABLE_Z_MOVEMENT}}}\n",
        f"{order_id}:{{'max_z-movements/m': {STABLE_Z_MOVEMENT}}}\n",
    ]
    tmp_path.joinpath("stability.txt").write_text("".join(lines))

    kpis = PackingPlanEvaluator(tmp_path).evaluate(packing_plans[order_id], orders[order_id])

    assert kpis["kpi_6"] == 1


@pytest.mark.parametrize(
    ("z_movement", "expected_stability"),
    [
        (0.0, 1),
        (STABILITY_Z_THRESHOLD, 1),
        (STABILITY_Z_THRESHOLD + 1e-6, 0),
    ],
)
def test_eval_stability_threshold(
    z_movement: float,
    expected_stability: int,
    tmp_path: Path,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests whether a pile is unstable only if the movement is bigger than the threshold."""
    order_id = "00100408"
    _write_stability_file(tmp_path, {order_id: z_movement})
    evaluator = PackingPlanEvaluator(tmp_path)
    evaluator.evaluate(packing_plans[order_id], orders[order_id])

    assert evaluator.eval_stability() == expected_stability


def test_eval_stability_raises_for_order_without_stability_check(
    tmp_path: Path, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """Tests whether a missing line for the evaluated order in the stability file raises a `ValueError`."""
    _write_stability_file(tmp_path, {"00100001": STABLE_Z_MOVEMENT})
    evaluator = PackingPlanEvaluator(tmp_path)
    evaluator.evaluate(packing_plans["00100408"], orders["00100408"])

    with pytest.raises(ValueError, match="order ids do not match"):
        evaluator.eval_stability()


def test_evaluate_marks_kpis_that_cannot_be_calculated(
    tmp_path: Path, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """
    Tests whether KPIs that raise an exception, e.g., because the stability check is missing, get the value
    `"method missing"` instead of aborting the evaluation.
    """
    _write_stability_file(tmp_path, {"00100001": STABLE_Z_MOVEMENT})

    kpis = PackingPlanEvaluator(tmp_path).evaluate(packing_plans["00100408"], orders["00100408"])

    assert kpis["kpi_6"] == "method missing"
    assert kpis["kpi_7"] == "method missing"
    assert kpis["kpi_9"] == "method missing"
    assert kpis["kpi_1"] == pytest.approx(EXPECTED_KPIS["00100408"]["kpi_1"])
    assert kpis["eval_score_height"] == pytest.approx(EXPECTED_KPIS["00100408"]["eval_score_height"])


def test_evaluate_unpalletized_order_ratio(
    stable_evaluator: PackingPlanEvaluator, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """Tests whether the ratio of items that are not in the packing plan is calculated."""
    order_id = "00100001"
    n_items_in_order = len(orders[order_id].item_sequence)
    n_items_in_packing_plan = len(packing_plans[order_id].actions)
    assert (n_items_in_order, n_items_in_packing_plan) == (44, 42)

    kpis = stable_evaluator.evaluate(packing_plans[order_id], orders[order_id])

    assert kpis["kpi_1"] == pytest.approx(2 / 44)


def test_evaluate_packing_plan_with_one_item_has_no_interlocking_ratio(
    stable_evaluator: PackingPlanEvaluator, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """Tests whether the interlocking ratio is undefined if no item is placed on another item."""
    order_id = "00100408"
    packing_plan = dataclasses.replace(packing_plans[order_id], actions=packing_plans[order_id].actions[:1])

    kpis = stable_evaluator.evaluate(packing_plan, orders[order_id])

    assert kpis["kpi_5"] is pd.NA
    assert kpis["kpi_1"] == pytest.approx(25 / 26)
    assert kpis["kpi_6"] == 1


def test_evaluate_raises_for_unknown_target(
    stable_evaluator: PackingPlanEvaluator, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """Tests whether an order with an unknown target raises a `ValueError`."""
    order_id = "00100408"
    order = orders[order_id]
    order_with_unknown_target = dataclasses.replace(
        order, properties=dataclasses.replace(order.properties, target="unknown-target")
    )

    with pytest.raises(ValueError, match="target unknown-target unknown"):
        stable_evaluator.evaluate(packing_plans[order_id], order_with_unknown_target)


def test_evaluate_can_be_repeated_with_the_same_evaluator(
    stable_evaluator: PackingPlanEvaluator, orders: dict[str, Order], packing_plans: dict[str, PackingPlan]
) -> None:
    """Tests whether the state of one evaluation does not leak into the next, i.e., the order does not matter."""
    first_run = evaluate_all(stable_evaluator, orders, packing_plans)
    second_run = evaluate_all(stable_evaluator, orders, packing_plans)

    assert second_run == first_run


def test_add_evaluation_kpis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether KPIs that were calculated elsewhere are written to the file."""
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", tmp_path / "output")
    kpis = {"order_id": "00100408", **EXPECTED_KPIS["00100408"]}
    evaluator = PackingPlanEvaluator(tmp_path)

    evaluator.add_evaluation_kpis(kpis)
    evaluator.write_to_file()

    orderwise = pd.read_excel(tmp_path / "output" / "evaluation.xlsx", sheet_name="orderwise", dtype={"order_id": str})
    records = orderwise.to_dict(orient="records")
    assert len(records) == 1
    assert records[0] == pytest.approx(kpis)


def test_write_to_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stable_evaluator: PackingPlanEvaluator,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests the content of `evaluation.xlsx` and whether the definition of the KPIs is copied next to it."""
    output_dir = tmp_path / "output"
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", output_dir)
    evaluate_all(stable_evaluator, orders, packing_plans)

    stable_evaluator.write_to_file(NUMBER_OF_ITEMS_IN_ORDERS)

    assert (output_dir / "kpi_definition.yaml").is_file()
    sheets = pd.read_excel(output_dir / "evaluation.xlsx", sheet_name=None, dtype={"order_id": str})
    assert list(sheets) == ["overview", "orderwise", "info"]

    orderwise = sheets["orderwise"]
    assert list(orderwise["order_id"]) == list(EXPECTED_KPIS)
    for order_id, expected_kpis in EXPECTED_KPIS.items():
        row = orderwise[orderwise["order_id"] == order_id].iloc[0].drop("order_id").to_dict()
        assert row == pytest.approx(expected_kpis)

    overview = sheets["overview"].set_index("Unnamed: 0")[0].to_dict()
    n_stable_items = sum(kpis["eval_score_absolute_n_stable_pal_items"] for kpis in EXPECTED_KPIS.values())
    assert overview["stable"] == pytest.approx(1.0)
    assert pd.isna(overview["unstable"])  # no unstable order
    assert overview["avg_eval_score_pal_ratio"] == pytest.approx(
        sum(kpis["eval_score_pal_ratio"] for kpis in EXPECTED_KPIS.values()) / 5
    )
    assert overview["avg_target_height/m"] == pytest.approx(
        sum(kpis["eval_score_height"] for kpis in EXPECTED_KPIS.values()) / 5
    )
    assert overview["n_stable_palletized_items"] == n_stable_items == 145
    assert overview["rating_algorithm"] == pytest.approx(145 / NUMBER_OF_ITEMS_IN_ORDERS)


def test_write_to_file_with_unstable_orders(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests the overview of `evaluation.xlsx` if two of the five orders are unstable."""
    output_dir = tmp_path / "output"
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", output_dir)
    z_movements = dict.fromkeys(orders, STABLE_Z_MOVEMENT)
    z_movements.update({"00100001": UNSTABLE_Z_MOVEMENT, "00100004": UNSTABLE_Z_MOVEMENT})
    _write_stability_file(tmp_path, z_movements)
    evaluator = PackingPlanEvaluator(tmp_path)
    evaluate_all(evaluator, orders, packing_plans)

    evaluator.write_to_file(NUMBER_OF_ITEMS_IN_ORDERS)

    overview = pd.read_excel(output_dir / "evaluation.xlsx", sheet_name="overview").set_index("Unnamed: 0")[0].to_dict()
    stable_items = 22 + 25 + 19
    assert overview["stable"] == pytest.approx(3 / 5)
    assert overview["unstable"] == pytest.approx(2 / 5)
    assert overview["n_stable_palletized_items"] == stable_items
    assert overview["rating_algorithm"] == pytest.approx(stable_items / NUMBER_OF_ITEMS_IN_ORDERS)


def test_write_to_file_writes_info_sheet(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stable_evaluator: PackingPlanEvaluator,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests whether the sheet `info` contains the platform, the Blender version and the commit of the evaluator."""
    output_dir = tmp_path / "output"
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", output_dir)
    monkeypatch.setattr(evaluator_module, "get_commit_of_evaluator", lambda: "abc1234")
    monkeypatch.setattr(evaluator_module, "get_github_url_of_evaluator", lambda commit: f"https://example.com/{commit}")
    evaluate_all(stable_evaluator, orders, packing_plans)

    stable_evaluator.write_to_file(
        NUMBER_OF_ITEMS_IN_ORDERS,
        blender_version="Blender 4.5.4 LTS",
        script_name="script_evaluate_packing_plan.py",
        arguments={"data": Path("example_data/5_bed-bpp.json"), "workers": 4, "background": True},
    )

    info = pd.read_excel(output_dir / "evaluation.xlsx", sheet_name="info", header=None, index_col=0)[1].to_dict()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", info.pop("evaluation_start"))
    assert info.pop("evaluation_duration/s") >= 0
    assert info == {
        "platform": platform.platform(),
        "blender_version": "Blender 4.5.4 LTS",
        "evaluator_commit": "abc1234",
        "evaluator_script": "script_evaluate_packing_plan.py",
        "arguments": '{\n  "data": "example_data/5_bed-bpp.json",\n  "workers": 4,\n  "background": true\n}',
    }

    # the commit is a link
    commit_cell = load_workbook(output_dir / "evaluation.xlsx")["info"]["B3"]
    assert commit_cell.value == "abc1234"
    assert commit_cell.hyperlink.target == "https://example.com/abc1234"


def test_write_to_file_marks_unknown_run_information(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stable_evaluator: PackingPlanEvaluator,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests whether the Blender version and script are `"unknown"` and the arguments empty if they are not given."""
    output_dir = tmp_path / "output"
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", output_dir)
    evaluate_all(stable_evaluator, orders, packing_plans)

    stable_evaluator.write_to_file(NUMBER_OF_ITEMS_IN_ORDERS)

    info = pd.read_excel(output_dir / "evaluation.xlsx", sheet_name="info", header=None, index_col=0)[1].to_dict()
    assert info["blender_version"] == UNKNOWN
    assert info["evaluator_script"] == UNKNOWN
    assert info["arguments"] == "{}"


def test_write_to_file_without_link_if_url_is_unknown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stable_evaluator: PackingPlanEvaluator,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests whether the commit is written without a link if its URL cannot be determined."""
    output_dir = tmp_path / "output"
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", output_dir)
    monkeypatch.setattr(evaluator_module, "get_commit_of_evaluator", lambda: "abc1234")
    monkeypatch.setattr(evaluator_module, "get_github_url_of_evaluator", lambda commit: None)
    evaluate_all(stable_evaluator, orders, packing_plans)

    stable_evaluator.write_to_file(NUMBER_OF_ITEMS_IN_ORDERS)

    commit_cell = load_workbook(output_dir / "evaluation.xlsx")["info"]["B3"]
    assert commit_cell.value == "abc1234"
    assert commit_cell.hyperlink is None


def test_get_commit_of_evaluator() -> None:
    """Tests whether the full hash of the current commit of the repository is returned."""
    expected = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, cwd=Path(__file__).parent
    ).stdout.strip()

    assert get_commit_of_evaluator() == expected
    assert len(expected) == 40


@pytest.mark.parametrize("error", GIT_ERRORS, ids=GIT_ERROR_IDS)
def test_get_commit_of_evaluator_if_it_cannot_be_determined(error: Exception, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether `"unknown"` is returned if Git is missing or the code is not in a repository."""

    def raise_error(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(evaluator_module.subprocess, "run", raise_error)

    assert get_commit_of_evaluator() == UNKNOWN


def fake_git(remote_url: str) -> Callable[..., str]:
    """
    Returns a replacement of the function that runs Git. The remote is `remote_url` and the repository root is the root
    of this repository.
    """
    repository_root = str(Path(evaluator_module.__file__).parents[3])

    def run_git(*arguments: str) -> str:
        if arguments == ("remote", "get-url", "origin"):
            return remote_url
        if arguments == ("rev-parse", "--show-toplevel"):
            return repository_root
        raise AssertionError(f"unexpected git command {arguments}")

    return run_git


@pytest.mark.parametrize(
    "remote_url",
    [
        "https://github.com/owner/repo.git",
        "https://github.com/owner/repo",
        "git@github.com:owner/repo.git",
        "git@github.com:owner/repo",
    ],
)
def test_get_github_url_of_evaluator(remote_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether the URL of the evaluator file at the commit is built from the HTTPS or the SSH remote."""
    monkeypatch.setattr(evaluator_module, "_run_git", fake_git(remote_url))

    assert get_github_url_of_evaluator("abc1234") == (
        "https://github.com/owner/repo/blob/abc1234/src/bed_bpp_env/evaluation/packing_plan_evaluator.py"
    )


def test_get_github_url_of_evaluator_for_other_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether there is no URL if the remote is not on GitHub."""
    monkeypatch.setattr(evaluator_module, "_run_git", fake_git("https://gitlab.com/owner/repo.git"))

    assert get_github_url_of_evaluator("abc1234") is None


def test_get_github_url_of_evaluator_for_unknown_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether there is no URL if the commit is unknown."""
    monkeypatch.setattr(evaluator_module, "_run_git", fake_git("https://github.com/owner/repo.git"))

    assert get_github_url_of_evaluator(UNKNOWN) is None


@pytest.mark.parametrize("error", GIT_ERRORS, ids=GIT_ERROR_IDS)
def test_get_github_url_of_evaluator_if_it_cannot_be_determined(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests whether there is no URL if Git is missing or the code is not in a repository."""

    def raise_error(*args: str) -> None:
        raise error

    monkeypatch.setattr(evaluator_module, "_run_git", raise_error)

    assert get_github_url_of_evaluator("abc1234") is None


def test_write_to_file_writes_the_start_of_the_evaluation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests whether the start time is the time at which the evaluator was created, not the time of writing."""
    output_dir = tmp_path / "output"
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", output_dir)
    _write_stability_file(tmp_path, dict.fromkeys(orders, STABLE_Z_MOVEMENT))
    before = datetime.now().replace(microsecond=0)
    evaluator = PackingPlanEvaluator(tmp_path)
    after = datetime.now()
    evaluate_all(evaluator, orders, packing_plans)

    evaluator.write_to_file(NUMBER_OF_ITEMS_IN_ORDERS)

    info = pd.read_excel(output_dir / "evaluation.xlsx", sheet_name="info", header=None, index_col=0)[1].to_dict()
    start_time = datetime.strptime(info["evaluation_start"], START_TIME_FORMAT)
    assert before <= start_time <= after


def test_write_to_file_writes_the_duration_of_the_evaluation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests whether the duration is the time from the creation of the evaluator until writing, in seconds."""
    output_dir = tmp_path / "output"
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", output_dir)
    performance_counter_values = iter([100.0, 102.45678])
    monkeypatch.setattr(evaluator_module, "perf_counter", lambda: next(performance_counter_values))
    _write_stability_file(tmp_path, dict.fromkeys(orders, STABLE_Z_MOVEMENT))
    evaluator = PackingPlanEvaluator(tmp_path)
    evaluate_all(evaluator, orders, packing_plans)

    evaluator.write_to_file(NUMBER_OF_ITEMS_IN_ORDERS)

    info = pd.read_excel(output_dir / "evaluation.xlsx", sheet_name="info", header=None, index_col=0)[1].to_dict()
    assert info["evaluation_duration/s"] == pytest.approx(2.457)


def test_write_to_file_fits_the_width_of_the_first_column(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stable_evaluator: PackingPlanEvaluator,
    orders: dict[str, Order],
    packing_plans: dict[str, PackingPlan],
) -> None:
    """Tests whether the first column of every sheet is wide enough for its longest value."""
    output_dir = tmp_path / "output"
    monkeypatch.setattr(evaluator_module, "EVALOUTPUTDIR", output_dir)
    evaluate_all(stable_evaluator, orders, packing_plans)

    stable_evaluator.write_to_file(NUMBER_OF_ITEMS_IN_ORDERS)

    workbook = load_workbook(output_dir / "evaluation.xlsx")
    for worksheet in workbook:
        longest_value = max(len(str(cell.value)) for cell in worksheet["A"] if cell.value is not None)
        assert worksheet.column_dimensions["A"].width == longest_value + FIRST_COLUMN_PADDING, worksheet.title
    # the widest value of the sheet `info` is the name `evaluation_duration/s`
    assert workbook["info"].column_dimensions["A"].width == len("evaluation_duration/s") + FIRST_COLUMN_PADDING
