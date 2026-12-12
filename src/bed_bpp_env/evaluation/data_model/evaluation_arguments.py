from dataclasses import dataclass
from pathlib import Path
from typing import Self

from bed_bpp_env.evaluation.arguments import (
    ARG_NAME_BLENDER_BACKGROUND,
    ARG_NAME_ORDER_PATH,
    ARG_NAME_PACKING_PLAN_PATH,
    ARG_NAME_RENDER_SCENE,
    ARG_NAME_RETRIES,
    ARG_NAME_TIMEOUT,
    ARG_NAME_WORKERS,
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
    timeout_seconds: float
    """The time in seconds that a single stability check may take."""
    retries: int
    """How often a failed stability check is run again."""

    @classmethod
    def from_parsed(cls, args: dict[str, str | Path | bool | int]) -> Self:
        """
        Creates the arguments of the evaluation from the parsed arguments.

        Args:
            args (dict[str, str | Path | bool | int]): The parsed arguments.

        Returns:
            EvaluationArguments: The arguments of the evaluation.

        Raises:
            ValueError: If the number of workers is smaller than 1, the timeout is not positive, or the number of
                retries is negative.
        """
        number_of_workers = args[ARG_NAME_WORKERS]
        if number_of_workers < 1:
            raise ValueError(f"the number of workers must be at least 1, got {number_of_workers}")
        timeout_seconds = args[ARG_NAME_TIMEOUT]
        if timeout_seconds <= 0:
            raise ValueError(f"the timeout must be positive, got {timeout_seconds}")
        retries = args[ARG_NAME_RETRIES]
        if retries < 0:
            raise ValueError(f"the number of retries must not be negative, got {retries}")

        return cls(
            order_sequence_path=Path(args[ARG_NAME_ORDER_PATH]),
            packing_plans_path=Path(args[ARG_NAME_PACKING_PLAN_PATH]),
            run_blender_in_background=args[ARG_NAME_BLENDER_BACKGROUND],
            render_scene=args[ARG_NAME_RENDER_SCENE],
            number_of_workers=number_of_workers,
            timeout_seconds=timeout_seconds,
            retries=retries,
        )
