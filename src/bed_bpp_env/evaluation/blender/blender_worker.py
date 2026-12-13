"""
This module keeps Blender instances open and runs stability checks in them, instead of starting a new Blender instance
for every packing plan. The Blender side is `stability_check_worker.py`, the communication is defined in
`worker_protocol`.
"""

import logging
import queue
import subprocess
import threading
from pathlib import Path
from time import monotonic
from types import TracebackType
from typing import IO, Self

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation.blender.stability_check import TEMPLATE_BLEND_PATH
from bed_bpp_env.evaluation.blender.worker_protocol import decode_response, encode_job
from bed_bpp_env.evaluation.data_model.stability_check_job import StabilityCheckJob

logger = logging.getLogger(__name__)

WORKER_SCRIPT_PATH = Path(__file__).parent / "stability_check_worker.py"
"""The path to the script that runs the stability checks in a long-running Blender instance."""

DEFAULT_TIMEOUT_SECONDS = 600.0
"""The default time in seconds that a single stability check may take, including rendering."""

CLOSE_TIMEOUT_SECONDS = 30
"""How long to wait for a Blender instance to end after its stdin is closed before it is killed."""


class BlenderWorkerError(RuntimeError):
    """Raised if a stability check in a long-running Blender instance fails or Blender ends unexpectedly."""


class BlenderWorker:
    """
    A long-running Blender instance in background mode that runs one stability check after the other. Blender is
    started with the first stability check and restarted if it ended unexpectedly or was killed after a timeout.

    The stdout of Blender is read by a separate thread, so that waiting for a response can be stopped after the timeout.
    """

    def __init__(
        self,
        blender_path: Path,
        template_path: Path = TEMPLATE_BLEND_PATH,
        worker_script_path: Path = WORKER_SCRIPT_PATH,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        """
        Args:
            blender_path (Path): The path to Blender.
            template_path (Path): The path to the template Blender file. Defaults to the template of the package.
            worker_script_path (Path): The path to the script that runs in Blender. Defaults to
                `stability_check_worker.py`.
            timeout_seconds (float): The time in seconds that a single stability check may take before Blender is
                killed. Defaults to `DEFAULT_TIMEOUT_SECONDS`.
        """
        self._timeout_seconds = timeout_seconds
        """The time in seconds that a single stability check may take."""
        self._command = [
            str(blender_path),
            "-b",
            str(template_path),
            "--python",
            str(worker_script_path),
            "--python-use-system-env",
            "--",
            str(template_path),
        ]
        """The command that starts Blender."""
        self._process: subprocess.Popen | None = None
        """The running Blender instance, or `None` if it is not started."""
        self._stdout_lines: queue.Queue[str | None] = queue.Queue()
        """The lines that Blender wrote to stdout. `None` marks the end of stdout, i.e., Blender ended."""

    @staticmethod
    def _read_lines(stdout: IO[str], lines: "queue.Queue[str | None]") -> None:
        """Puts every line of the given stdout into the queue and finally `None`. It runs in a separate thread."""
        for line in stdout:
            lines.put(line)
        lines.put(None)

    def _ensure_started(self) -> subprocess.Popen:
        """Starts Blender and the thread that reads its stdout if Blender is not running and returns the process."""
        if self._process is None or self._process.poll() is not None:
            logger.info("start a Blender instance for stability checks")
            self._process = subprocess.Popen(
                self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1
            )
            # a new queue, so that no line of a previous instance is read
            self._stdout_lines = queue.Queue()
            threading.Thread(
                target=self._read_lines, args=(self._process.stdout, self._stdout_lines), daemon=True
            ).start()
        return self._process

    def _fail(self, message: str) -> BlenderWorkerError:
        """Ends the Blender instance after a failure, so that it is restarted with the next check."""
        if self._process is not None:
            self._process.kill()
            self._process.wait()
            self._process = None
        return BlenderWorkerError(message)

    def run_stability_check(
        self,
        order: Order,
        packing_plan: PackingPlan,
        output_dir: Path,
        colors: dict,
        render_scene: bool = False,
    ) -> dict[str, float]:
        """
        Runs the stability check of the packing plan in the Blender instance. The result is appended to
        `stability.txt` in the output directory, as in `run_blender_stability_check_in_subprocess`.

        Args:
            order (Order): The order for that the packing plan was generated.
            packing_plan (PackingPlan): The packing plan that is evaluated.
            output_dir (Path): The directory the output is written to.
            colors (dict): The colors that are used for coloring the items.
            render_scene (bool): Indicates whether the scene is rendered. Defaults to `False`.

        Returns:
            dict[str, float]: The mean and the maximum movement of the items in z-direction in meters.

        Raises:
            BlenderWorkerError: If the check fails in Blender, Blender ends during the check, or the check takes longer
                than the timeout. In the last case, Blender is killed and started again with the next check.
        """
        process = self._ensure_started()
        job = StabilityCheckJob(
            order_number=packing_plan.id,
            target_name=order.properties.target,
            serialized_actions=[action.to_dict() for action in packing_plan.actions],
            item_custom_color_name_map=colors,
            output_dir=output_dir,
            render_scene=render_scene,
        )
        try:
            process.stdin.write(encode_job(job))
            process.stdin.flush()
        except BrokenPipeError:
            raise self._fail(f"Blender ended before the stability check of {packing_plan.id}") from None

        deadline = monotonic() + self._timeout_seconds
        while True:
            try:
                line = self._stdout_lines.get(timeout=max(0.0, deadline - monotonic()))
            except queue.Empty:
                raise self._fail(
                    f"stability check of {packing_plan.id} took longer than {self._timeout_seconds} seconds, "
                    "Blender is killed"
                ) from None
            if line is None:
                break

            response = decode_response(line)
            if response is None:
                logger.debug(f"blender: {line.rstrip()}")
                continue
            if response.order_number != packing_plan.id:
                raise self._fail(f"expected the response for {packing_plan.id}, got {response.order_number}")
            if response.error is not None:
                raise BlenderWorkerError(f"stability check of {packing_plan.id} failed in Blender:\n{response.error}")
            return response.movements

        return_code = process.wait()
        raise self._fail(f"Blender ended with code {return_code} during the stability check of {packing_plan.id}")

    def close(self) -> None:
        """Ends the Blender instance by closing its stdin. It is killed if it does not end in time."""
        if self._process is None:
            return
        process, self._process = self._process, None
        try:
            process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            process.wait(timeout=CLOSE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            logger.warning("a Blender instance did not end in time and is killed")
            process.kill()
            process.wait()


class BlenderWorkerPool:
    """
    A fixed number of long-running Blender instances. A stability check is run by the next free instance, so the pool
    can be used by as many threads as it has instances. Use it as context manager to end all instances. The method
    `run_stability_check` is a `StabilityCheck`.
    """

    def __init__(
        self,
        blender_path: Path,
        number_of_workers: int,
        template_path: Path = TEMPLATE_BLEND_PATH,
        worker_script_path: Path = WORKER_SCRIPT_PATH,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        """
        Args:
            blender_path (Path): The path to Blender.
            number_of_workers (int): The number of Blender instances. They are only started when they are needed.
            template_path (Path): The path to the template Blender file. Defaults to the template of the package.
            worker_script_path (Path): The path to the script that runs in Blender. Defaults to
                `stability_check_worker.py`.
            timeout_seconds (float): The time in seconds that a single stability check may take before its Blender
                instance is killed. Defaults to `DEFAULT_TIMEOUT_SECONDS`.
        """
        self._workers = [
            BlenderWorker(blender_path, template_path, worker_script_path, timeout_seconds)
            for _ in range(number_of_workers)
        ]
        """All Blender instances of this pool."""
        self._idle_workers: queue.Queue[BlenderWorker] = queue.Queue()
        """The Blender instances that do not run a stability check at the moment."""
        for worker in self._workers:
            self._idle_workers.put(worker)

    def run_stability_check(
        self,
        order: Order,
        packing_plan: PackingPlan,
        output_dir: Path,
        colors: dict,
        render_scene: bool = False,
    ) -> dict[str, float]:
        """
        Runs the stability check in the next free Blender instance and waits for one if all are busy. See
        `BlenderWorker.run_stability_check` for the arguments.
        """
        worker = self._idle_workers.get()
        try:
            return worker.run_stability_check(order, packing_plan, output_dir, colors, render_scene)
        finally:
            self._idle_workers.put(worker)

    def close(self) -> None:
        """Ends all Blender instances."""
        for worker in self._workers:
            worker.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()
