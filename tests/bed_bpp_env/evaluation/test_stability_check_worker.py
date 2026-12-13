"""
Tests the loop of `stability_check_worker`, which runs inside Blender and answers the jobs of the Python process.

`bpy` exists only in Blender, so it is replaced by a mock, and the stability check itself, which needs Blender, is
replaced by a function that records its calls. The scene code is covered by `test_blender_integration.py`.
"""

import io
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from bed_bpp_env.evaluation.blender.worker_protocol import decode_response, encode_job
from bed_bpp_env.evaluation.data_model.stability_check_job import StabilityCheckJob

TEMPLATE = Path("template.blend")
"""The template that the worker opens before every job."""

MOVEMENTS = {"mean_z-movements/m": 0.01, "max_z-movements/m": 0.02}
"""The movements that the replaced stability check returns."""


class FlushCounter(io.StringIO):
    """A replacement of stdout that counts how often it is flushed."""

    def __init__(self) -> None:
        super().__init__()
        self.flushes = 0

    def flush(self) -> None:
        self.flushes += 1
        super().flush()


@pytest.fixture
def worker(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    """
    The module of the worker, imported with a mock instead of `bpy`. The modules that were imported with the mock are
    removed afterwards, so that they do not stay in the session.
    """
    modules_before = set(sys.modules)
    monkeypatch.setitem(sys.modules, "bpy", MagicMock())
    from bed_bpp_env.evaluation.blender import stability_check_worker

    yield stability_check_worker
    for name in set(sys.modules) - modules_before:
        if name.startswith("bed_bpp_env.evaluation.blender"):
            del sys.modules[name]


def job(order_number: str) -> StabilityCheckJob:
    """Creates a job for the given order, whose content is not used since the stability check is replaced."""
    return StabilityCheckJob(order_number, "euro-pallet", [], {}, Path("output"), False)


def run_worker(worker: ModuleType, monkeypatch: pytest.MonkeyPatch, input_text: str) -> tuple[list[str], FlushCounter]:
    """
    Runs the loop of the worker with the given input and returns the calls of the replaced Blender functions, in the
    order in which they happened, and the replaced stdout.
    """
    calls: list[str] = []
    worker.bpy.ops.wm.open_mainfile.side_effect = lambda filepath: calls.append(f"open {filepath}")

    def stability_check(replaced_job: StabilityCheckJob) -> dict[str, float]:
        calls.append(f"check {replaced_job.order_number}")
        if replaced_job.order_number.startswith("bad"):
            raise ValueError("target unknown")
        return MOVEMENTS

    stdout = FlushCounter()
    monkeypatch.setattr(worker, "run_stability_check_in_blender", stability_check)
    monkeypatch.setattr(sys, "stdin", io.StringIO(input_text))
    monkeypatch.setattr(sys, "stdout", stdout)

    worker.run_worker(TEMPLATE)
    return calls, stdout


def test_every_job_is_answered_in_order_with_its_movements(worker: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether each job gets one response, and whether the response is flushed so that Python can read it."""
    calls, stdout = run_worker(worker, monkeypatch, encode_job(job("1")) + encode_job(job("2")))

    responses = [decode_response(line) for line in stdout.getvalue().splitlines()]
    assert [(response.order_number, response.movements, response.error) for response in responses] == [
        ("1", MOVEMENTS, None),
        ("2", MOVEMENTS, None),
    ]
    assert stdout.flushes == 2


def test_the_template_is_opened_again_before_every_job(worker: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether every stability check starts from the template, as in a new Blender instance."""
    calls, _ = run_worker(worker, monkeypatch, encode_job(job("1")) + encode_job(job("2")))

    assert calls == ["open template.blend", "check 1", "open template.blend", "check 2"]


def test_a_failed_job_is_answered_with_an_error_and_the_next_job_is_run(
    worker: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests whether an error in a job is reported with its traceback, and does not end the worker."""
    calls, stdout = run_worker(worker, monkeypatch, encode_job(job("bad-1")) + encode_job(job("2")))

    failed, succeeded = [decode_response(line) for line in stdout.getvalue().splitlines()]
    assert (failed.order_number, failed.movements) == ("bad-1", None)
    assert "ValueError: target unknown" in failed.error
    assert "Traceback" in failed.error
    assert (succeeded.order_number, succeeded.movements, succeeded.error) == ("2", MOVEMENTS, None)
    assert calls[-2:] == ["open template.blend", "check 2"]


def test_empty_lines_are_skipped(worker: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether a blank line is no job and gets no response."""
    calls, stdout = run_worker(worker, monkeypatch, "\n" + encode_job(job("1")) + "  \n")

    assert calls == ["open template.blend", "check 1"]
    assert len(stdout.getvalue().splitlines()) == 1


def test_the_worker_ends_when_there_are_no_more_jobs(worker: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests whether the loop returns when the input is closed, which ends Blender."""
    calls, stdout = run_worker(worker, monkeypatch, "")

    assert calls == []
    assert stdout.getvalue() == ""
