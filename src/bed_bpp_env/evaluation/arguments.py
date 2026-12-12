"""
This module contains the command line arguments of the parallel packing plan evaluation. They are bundled in the
dataclass `EvaluationArguments`.
"""

import argparse
import logging
import os
from collections.abc import Callable

from bed_bpp_env.utils import getPathToExampleData

logger = logging.getLogger(__name__)

ARG_NAME_ORDER_PATH = "data"
ARG_NAME_PACKING_PLAN_PATH = "packing_plan"
ARG_NAME_BLENDER_BACKGROUND = "background"
ARG_NAME_RENDER_SCENE = "render"
ARG_NAME_WORKERS = "workers"
ARG_NAME_TIMEOUT = "timeout"
ARG_NAME_RETRIES = "retries"

DEFAULT_NUMBER_OF_WORKERS = max(1, (os.cpu_count() or 2) - 1)
"""The default number of Blender stability checks that run at the same time. One core is left for the main process."""

DEFAULT_TIMEOUT_SECONDS = 600.0
"""The default time in seconds that a single stability check may take, including rendering."""

DEFAULT_RETRIES = 1
"""The default number of times a failed stability check is run again."""


def add_evaluation_arguments(parser: argparse._ActionsContainer) -> None:
    """
    Adds the arguments of the packing plan evaluation to the given parser.

    Args:
        parser (argparse._ActionsContainer): The parser or the argument group to which the arguments are added.
    """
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
    parser.add_argument(
        f"--{ARG_NAME_TIMEOUT}",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="Defines how many seconds a single stability check may take, including rendering, before Blender is "
        f"stopped and the order counts as failed. Only applies if Blender runs in background. Defaults to "
        f"{DEFAULT_TIMEOUT_SECONDS:g} seconds.",
    )
    parser.add_argument(
        f"--{ARG_NAME_RETRIES}",
        type=int,
        default=DEFAULT_RETRIES,
        help="Defines how often a failed stability check, e.g., after a crash or a timeout of Blender, is run again. "
        "The retries run after all other stability checks. 0 turns retrying off. Defaults to "
        f"{DEFAULT_RETRIES}.",
    )

def confirm_blender_windows(number_of_workers: int, ask: Callable[[str], str] = input) -> bool:
    """
    Warns that Blender is not run in background and asks whether to continue. In this case, a new Blender instance with
    a window is opened for every packing plan, instead of keeping Blender instances open in background.

    Args:
        number_of_workers (int): The number of stability checks that run in parallel, i.e., of open Blender windows.
        ask (Callable[[str], str]): Asks the user and returns the answer. Defaults to `input`.

    Returns:
        bool: `True` if the user answers with "y" or "yes", ignoring the case, else `False`.
    """
    logger.warning(
        "Blender is not run in background: a new Blender instance with a window is opened for every packing plan, up "
        f"to {number_of_workers} at the same time. This is slower than running Blender in background."
    )
    answer = ask("Continue? [y/N] ")
    return answer.strip().lower() in ("y", "yes")
