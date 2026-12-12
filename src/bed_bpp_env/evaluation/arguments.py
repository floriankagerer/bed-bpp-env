"""
This module contains the command line arguments of the parallel packing plan evaluation.
"""

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from bed_bpp_env.utils import getPathToExampleData

ARG_NAME_ORDER_PATH = "data"
ARG_NAME_PACKING_PLAN_PATH = "packing_plan"
ARG_NAME_BLENDER_BACKGROUND = "background"
ARG_NAME_RENDER_SCENE = "render"
ARG_NAME_WORKERS = "workers"

DEFAULT_NUMBER_OF_WORKERS = max(1, (os.cpu_count() or 2) - 1)
"""The default number of Blender stability checks that run at the same time. One core is left for the main process."""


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


@dataclass(frozen=True)
class EvaluationArguments:
    """The arguments of the packing plan evaluation."""

    order_sequence_path: Path
    """The path to the file that contains the order sequence."""
    packing_plans_path: Path
    """The path to the file that contains the packing plans."""
    run_blender_in_background: bool
    """Indicates whether Blender is run in background."""
    render_scene: bool
    """Indicates whether the scene is rendered."""
    number_of_workers: int
    """The number of stability checks and KPI calculations that run in parallel."""

    @classmethod
    def from_parsed(cls, args: dict[str, str | Path | bool | int]) -> Self:
        """
        Creates the arguments of the evaluation from the parsed arguments.

        Args:
            args (dict[str, str | Path | bool | int]): The parsed arguments.

        Returns:
            EvaluationArguments: The arguments of the evaluation.

        Raises:
            ValueError: If the number of workers is smaller than 1.
        """
        number_of_workers = args[ARG_NAME_WORKERS]
        if number_of_workers < 1:
            raise ValueError(f"the number of workers must be at least 1, got {number_of_workers}")

        return cls(
            order_sequence_path=Path(args[ARG_NAME_ORDER_PATH]),
            packing_plans_path=Path(args[ARG_NAME_PACKING_PLAN_PATH]),
            run_blender_in_background=args[ARG_NAME_BLENDER_BACKGROUND],
            render_scene=args[ARG_NAME_RENDER_SCENE],
            number_of_workers=number_of_workers,
        )
