"""
This module contains a packing plan evaluator class.
"""

import ast
import json
import logging
import platform
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd
from openpyxl.worksheet.worksheet import Worksheet
from pandas.api.typing import NAType

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.environment.cuboid import Cuboid
from bed_bpp_env.environment.space_3d import Space3D
from bed_bpp_env.evaluation import EVALOUTPUTDIR
from bed_bpp_env.evaluation.kpis import FILE_KPI_DEFINITION, KPI_DEFINITION, KPIs

logger = logging.getLogger(__name__)

EVALUATION_HEIGHT = 1000 * KPI_DEFINITION["eval_score_pal_ratio"].get("threshold")
"""The threshold of the height for which items count as unpalletized in the score evaluation in millimeters."""
STABILITY_Z_THRESHOLD = KPI_DEFINITION["stability"].get("threshold")
"""Indicates at which value of the z-movements in meters of any item the target counts as unstable."""

START_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
"""The format of the start time of the evaluation in the file, i.e., `YYYY-MM-DD HH:MM:SS`."""

FIRST_COLUMN_PADDING = 2
"""The number of characters that are added to the width of the first column in the file for a better readability."""

UNKNOWN = "unknown"
"""The value of an information in the evaluation file that could not be determined."""

VALUE_STABLE = 1
"""The value of the stability KPI for a stable pile."""
VALUE_UNSTABLE = 0
"""The value of the stability KPI for an unstable pile."""


GITHUB_REMOTE_PATTERN = re.compile(
    r"^(?:https://github\.com/|git@github\.com:)(?P<repository>[^/]+/[^/]+?)(?:\.git)?/?$"
)
"""Matches the URL of a remote on GitHub, either with HTTPS or with SSH, and extracts `owner/repository`."""


def _run_git(*arguments: str) -> str:
    """
    Runs Git in the folder of this module.

    Args:
        *arguments (str): The arguments of the Git command.

    Returns:
        str: The output of the command without surrounding whitespace.

    Raises:
        OSError: If Git is not installed.
        subprocess.CalledProcessError: If the command fails, e.g., because the code is not in a Git repository.
    """
    result = subprocess.run(
        ["git", "-C", str(Path(__file__).parent), *arguments], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def _fit_width_of_first_column(worksheet: Worksheet) -> None:
    """
    Sets the width of the first column of the worksheet so that its longest value is completely visible.

    Args:
        worksheet (Worksheet): The worksheet whose first column is adjusted.
    """
    longest_value = max((len(str(cell.value)) for cell in worksheet["A"] if cell.value is not None), default=0)
    worksheet.column_dimensions["A"].width = longest_value + FIRST_COLUMN_PADDING


def get_commit_of_evaluator() -> str:
    """
    Returns the hash of the commit of the repository that contains this module, i.e., the version of the code that
    evaluates the packing plans.

    Returns:
        str: The full hash of the commit, or `"unknown"` if it cannot be determined, e.g., if Git is not installed or
            the code is not in a Git repository.
    """
    try:
        return _run_git("rev-parse", "HEAD")
    except (OSError, subprocess.CalledProcessError):
        logger.warning("could not determine the commit of the evaluator")
        return UNKNOWN


def get_github_url_of_evaluator(commit: str) -> str | None:
    """
    Returns the URL of this module on GitHub as it is in the given commit.

    Args:
        commit (str): The hash of the commit.

    Returns:
        str | None: The URL, or `None` if it cannot be determined, e.g., if the commit is unknown or the remote
            `origin` is not on GitHub.
    """
    if commit == UNKNOWN:
        return None

    try:
        remote_url = _run_git("remote", "get-url", "origin")
        repository_root = Path(_run_git("rev-parse", "--show-toplevel"))
    except (OSError, subprocess.CalledProcessError):
        logger.warning("could not determine the remote of the evaluator")
        return None

    match = GITHUB_REMOTE_PATTERN.match(remote_url)
    if match is None:
        logger.warning(f"the remote {remote_url} is not on GitHub")
        return None

    path_in_repository = Path(__file__).resolve().relative_to(repository_root.resolve()).as_posix()
    return f"https://github.com/{match.group('repository')}/blob/{commit}/{path_in_repository}"


class PackingPlanEvaluator:
    """
    An instance of this class evaluates a packing plan. It is designed that for a complete output file of a solver,
    every order is evaluated and finally, the means of the KPIs are calculated. The used evaluation criteria are defined
    in `kpi_definition.yaml` and the results are stored in the evaluation output folder with the name
    `evaluation.xlsx`.
    """

    def __init__(self, evaluation_output_dir: Path = EVALOUTPUTDIR) -> None:
        """
        Args:
            evaluation_output_dir (Path): The directory that contains the file `stability.txt` with the results of the
                Blender stability checks. Defaults to the evaluation output directory of the current run.
        """
        self._evaluation_output_dir = evaluation_output_dir
        """The directory that contains the results of the Blender stability checks."""
        self._evaluation_kpis = []
        """The values of the KPIs for each order that are stored in a file."""
        self._order_id = ""
        """The ID of the order for which the currently investigated packing plan was created."""
        self._order = {}
        """The order for which the currently investigated packing plan was created."""
        self._packing_plan = []
        """The packing plan that is currently investigated. It is a list of actions."""
        self._kpis = KPIs()
        """An instance of this class is responsible for the calculation of the KPIs. It is coupled with the target
        space."""
        self._target_space = Space3D()
        """The target that represents the rebuilt packing plan."""

    def eval_stability(self) -> Literal[0, 1]:
        """
        Evaluates the results of the Blender rigid body simulation and decides whether a packing plan produces a stable
        outcome.

        It is checked whether the maximum movement of an item in z-direction is bigger than a given threshold in the
        stability file that is produced by the rigid body simulation.

        Returns:
            Literal[0, 1]: Either `1` for stable piles or `0` for unstable ones.

        Raises:
            ValueError: If the stability file contains no line for the currently investigated order.
        """
        with open(self._evaluation_output_dir.joinpath("stability.txt")) as file:
            stability_information = file.readlines()

        # the last line of the order in the file is the correct one
        for line in reversed(stability_information):
            order_in_line, value = line.split(":", maxsplit=1)

            if order_in_line == self._order_id:
                # found the correct line
                value_dict = ast.literal_eval(value)
                if value_dict.get("max_z-movements/m") > STABILITY_Z_THRESHOLD:
                    return VALUE_UNSTABLE
                return VALUE_STABLE

        raise ValueError("order ids do not match")

    def eval_support_area(self) -> float:
        """
        Evaluates the support areas of all items in a packing plan.

        The value of this KPI is in [0, 1).

        Returns:
            float: The mean of the support areas of all items in a packing plan.
        """
        return self._kpis.getMeanSupportArea()

    def eval_volume_utilization(self) -> float:
        """
        Evaluates how many times the volume of the items is needed on the target caused by the pile of a packing plan.

        The value of this KPI is in [1, infinity).

        Returns:
            float: How many times the volume of the items is needed on the target caused by the pile of a packing plan.
        """
        return self._kpis.getVolumeUtilization()

    def eval_max_height_on_target(self) -> float:
        """
        Evaluates the height of a pile. It returns the biggest height in meters.

        The value of this KPI is in [0, infinity).

        Returns:
            float: The highest point of a pile in meters.
        """
        return self._kpis.getMaxHeightOnTarget() / 1000.0

    def eval_unpalletized_order_ratio(self) -> float:
        """
        Evaluates the ratio of the number of unpalletized items to the number of items in an order. This KPI can be
        understood as how many percent of an order are not palletized.

        Returns:
            float: The ratio of an order that is not palletized.
        """
        n_items_in_order = len(self._order.item_sequence)
        n_items_unpalletized = n_items_in_order - len(self._packing_plan)

        return float(n_items_unpalletized / n_items_in_order)

    def eval_score_palletizing_height(self, eval_height_level: int = EVALUATION_HEIGHT) -> float:
        """
        Returns the height of the highest pile of a given packing plan, where all items that are not completely below
        the parameter `eval_height_level` are removed.

        Args:
            eval_height_level (int): The height level in millimeters.

        Returns:
            float: The value of the highest pile in meters.
        """
        max_height_in_mm = self._target_space.getMaximumHeightBelowHeightLevel(eval_height_level)
        return round(max_height_in_mm / 1000.0, 3)

    def eval_score_order_palletizing_ratio(self, eval_height_level: int = EVALUATION_HEIGHT) -> float:
        """
        Calculates the ratio of the number of palletized items to the number of items in an order with respect to the
        stability of the pile.

        Args:
            eval_height_level (int): The height level in millimeters.

        Returns:
            float: For stable piles this is the value of the palletizing order ratio, else it is 0.
        """
        is_stable = self.eval_stability()
        n_items_in_order = len(self._order.item_sequence)
        n_items_above_eval_height_level = self._target_space.getItemsAboveHeightLevel(eval_height_level)
        n_items_on_pallet = len(self._target_space.getPlacedItems())

        palletizing_ratio = (n_items_on_pallet - n_items_above_eval_height_level) / n_items_in_order
        return is_stable * palletizing_ratio

    def eval_score_absolute_n_stable_palletized_items(self, eval_height_level: int = EVALUATION_HEIGHT) -> int:
        """
        Counts the total number of items that were palletized in a stable manner below the given height level.

        If the built pile was unstable, this method returns `0`.

        Args:
            eval_height_level (int): The height level in millimeters.

        Returns:
            int: For stable piles this is the number of items below the height level, else it is 0.
        """
        is_stable = self.eval_stability()
        n_items_above_eval_height_level = self._target_space.getItemsAboveHeightLevel(eval_height_level)
        n_items_below_eval_height_level = len(self._target_space.getPlacedItems()) - n_items_above_eval_height_level

        return is_stable * n_items_below_eval_height_level

    def eval_interlocking_ratio(self) -> float | NAType:
        """
        Evaluates the interlocking ratio of the packing plan. Items that are considered for this KPI are not directly
        placed at the target.

        Returns:
            float | NAType: The interlocking ratio of the packing plan, or `pd.NA` if all items are placed directly at
                the target.
        """
        placed_items = self._target_space.getPlacedItems()
        interlocking_ratio_numerator = 0
        interlocking_ratio_denominator = 0

        for item in placed_items:
            n_items_below_item = len(item.items_below)

            if n_items_below_item != 0:
                # item is not directly placed on target
                interlocking_ratio_denominator += 1

                # check whether item contributes to the numerator: it either lies on several items or on a single one
                # with a different orientation than the first placed item
                if n_items_below_item > 1 or item.orientation != placed_items[0].orientation:
                    interlocking_ratio_numerator += 1

        logger.debug(f"r_interl = {interlocking_ratio_numerator} / {interlocking_ratio_denominator}")

        if interlocking_ratio_denominator == 0:
            return pd.NA
        return float(interlocking_ratio_numerator / interlocking_ratio_denominator)

    def evaluate(self, packing_plan: PackingPlan, order: Order) -> dict:
        """
        Evaluates the packing plan for a given order.

        Args:
            packing_plan (PackingPlan): The result of an algorithm for the order.
            order (Order): The order for which the packing plan was created.

        Returns:
            dict: The values of the KPIs of the currently investigated packing plan.

        Raises:
            ValueError: If the target of the order is unknown.

        Examples:
            >>> evaluator.evaluate(packing_plan, order)
            {
                'order_id': '00100001',
                'kpi_1': 0.0,
                'kpi_2': 1.277017760536967,
                'kpi_3': 3.97,
                'kpi_4': 0.8335259392910519,
                'kpi_5': 1,
                'kpi_6': 1,
                'eval_score_pal_ratio': 0.7272727272727273,
                'eval_score_height': 1.849,
                'eval_score_absolute_n_stable_pal_items': 32
            }
        """
        order_id = packing_plan.id
        self._order_id = order_id

        self._order = order
        self._packing_plan = packing_plan.actions

        logger.info(f"evaluate order {order_id}")

        # rebuild target space
        target = self._order.properties.target
        if target == "euro-pallet":
            target_size = (1200, 800)
        elif target == "rollcontainer":
            target_size = (800, 700)
        else:
            raise ValueError(f"target {target} unknown")
        self._target_space.reset(target_size)

        self._kpis.reset(self._target_space, self._order)

        for action in self._packing_plan:
            cuboid = Cuboid(action.item)
            cuboid.set_orientation(action.orientation)
            self._target_space.addItem(cuboid, action.orientation, action.flb_coordinates.xyz)
            self._kpis.update()

        # obtain the values of the KPIs
        kpis_dict = {"order_id": self._order_id}
        for kpi_def_dict in KPI_DEFINITION.values():
            logger.info(kpi_def_dict)
            try:
                kpi_method = getattr(self, kpi_def_dict.get("method"))
                if "eval_score" in kpi_def_dict.get("name"):
                    kpis_dict[kpi_def_dict.get("name")] = kpi_method()
                else:
                    kpis_dict[f"kpi_{kpi_def_dict.get('num')}"] = kpi_method()
            except Exception:
                msg = "method missing"
                logger.warning(msg)
                logger.exception(f"the KPI method {kpi_def_dict.get('method')} failed")
                kpis_dict[f"kpi_{kpi_def_dict.get('num')}"] = msg

        self._evaluation_kpis.append(kpis_dict)
        return kpis_dict

    def add_evaluation_kpis(self, kpis: dict) -> None:
        """
        Adds the KPIs of a packing plan that was evaluated elsewhere, e.g., by an evaluator in another process, so that
        they are written to the file.

        Args:
            kpis (dict): The values of the KPIs as returned by `evaluate`.
        """
        self._evaluation_kpis.append(kpis)

    def write_to_file(
        self,
        total_amount_items: int = 1,
        blender_version: str = UNKNOWN,
        script_name: str = UNKNOWN,
        arguments: dict | None = None,
        start_time: datetime | None = None,
        duration_seconds: float | None = None,
    ) -> None:
        """
        Writes the stored values of the KPIs to a file with the name `evaluation.xlsx`. The sheet `info` of the file
        contains the platform, the Blender version, the commit of the evaluator, the script that was run, its
        arguments, the start time and the duration of the evaluation. The commit is a link to the file of the evaluator
        at this commit on GitHub.

        Args:
            total_amount_items (int): The total number of items in all orders. It is used to calculate the rating of the
                algorithm.
            blender_version (str): The version of Blender that ran the stability checks, e.g., "Blender 4.5.4 LTS".
            script_name (str): The name of the script that ran the evaluation, e.g.,
                "script_evaluate_packing_plan_parallel.py".
            arguments (dict | None): The arguments the script was run with. They are stored as JSON with an indentation
                of 2, values that are not serializable, e.g., paths, are stored as strings. If `None`, no arguments are
                stored.
            start_time (datetime | None): The local time at which the evaluation started. It is written as
                `YYYY-MM-DD HH:MM:SS`, or `"unknown"` if it is not given.
            duration_seconds (float | None): The time in seconds that the evaluation took. It is written with a
                precision of milliseconds, or as `"unknown"` if it is not given.
        """
        df_orderwise_evaluation = pd.DataFrame(data=self._evaluation_kpis)

        # get the column names in the dataframe
        stability_col_name = f"kpi_{KPI_DEFINITION['stability'].get('num')}"

        # calculate overview KPIs
        stability_ratios = df_orderwise_evaluation[stability_col_name].value_counts(normalize=True)
        n_stable_items = df_orderwise_evaluation["eval_score_absolute_n_stable_pal_items"].sum()
        overview_dict = {
            "stable": stability_ratios.get(VALUE_STABLE),
            "unstable": stability_ratios.get(VALUE_UNSTABLE),
            "avg_eval_score_pal_ratio": df_orderwise_evaluation["eval_score_pal_ratio"].mean(),
            "avg_target_height/m": df_orderwise_evaluation["eval_score_height"].mean(),
            "n_stable_palletized_items": n_stable_items,
            "rating_algorithm": n_stable_items / total_amount_items,
        }
        logger.info(f"SCORE OF ALGORITHM = {round(overview_dict['rating_algorithm'], 6)}")
        overview_df = pd.DataFrame.from_dict(overview_dict, orient="index")

        commit = get_commit_of_evaluator()
        info_dict = {
            "platform": platform.platform(),
            "blender_version": blender_version,
            "evaluator_commit": commit,
            "evaluator_script": script_name,
            "arguments": json.dumps(arguments or {}, indent=2, default=str),
            "evaluation_start": UNKNOWN if start_time is None else start_time.strftime(START_TIME_FORMAT),
            "evaluation_duration/s": UNKNOWN if duration_seconds is None else round(duration_seconds, 3),
        }
        info_df = pd.DataFrame.from_dict(info_dict, orient="index")

        EVALOUTPUTDIR.mkdir(exist_ok=True)
        shutil.copy(FILE_KPI_DEFINITION, EVALOUTPUTDIR.joinpath(FILE_KPI_DEFINITION.name))

        with pd.ExcelWriter(EVALOUTPUTDIR.joinpath("evaluation.xlsx"), mode="w") as writer:
            overview_df.to_excel(writer, sheet_name="overview", index=True)
            df_orderwise_evaluation.to_excel(writer, sheet_name="orderwise", index=False)
            info_df.to_excel(writer, sheet_name="info", index=True, header=False)

            for worksheet in writer.sheets.values():
                _fit_width_of_first_column(worksheet)

            commit_url = get_github_url_of_evaluator(commit)
            if commit_url is not None:
                # the values are in the second column, the rows start with 1
                commit_cell = writer.sheets["info"].cell(row=list(info_dict).index("evaluator_commit") + 1, column=2)
                commit_cell.hyperlink = commit_url
                commit_cell.style = "Hyperlink"
