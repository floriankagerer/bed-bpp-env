"""
Tests the module `blender_worker` of the Blender evaluation.

Instead of Blender, a fake executable is started that speaks the same protocol: it answers every job with fixed
movements, answers orders whose ID starts with "error" with an error, ends with exit code 3 for orders whose ID starts
with "crash", and hangs for orders whose ID starts with "hang". Every start of the fake is recorded in a file, so the
tests can count the started instances.
"""

import dataclasses
import stat
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import pytest

from bed_bpp_env.data_model.order import Order
from bed_bpp_env.data_model.packing_plan import PackingPlan
from bed_bpp_env.evaluation.blender.blender_worker import BlenderWorker, BlenderWorkerError, BlenderWorkerPool
from bed_bpp_env.io_utils import load_order_sequence, load_packing_plan_sequence
from bed_bpp_env.utils import getPathToExampleData

MOVEMENTS = {"mean_z-movements/m": 0.0, "max_z-movements/m": 0.001}
"""The movements that the fake Blender returns."""

FAKE_WORKER = """
import sys
import time
from bed_bpp_env.evaluation.blender.worker_protocol import decode_job, encode_response
from bed_bpp_env.evaluation.data_model.stability_check_response import StabilityCheckResponse

with open(sys.argv[1], "a") as starts:
    starts.write("started\\n")
print("Blender 4.5.4 LTS (fake)", flush=True)
for line in sys.stdin:
    job = decode_job(line)
    order_number = job.order_number
    if order_number.startswith("crash"):
        sys.exit(3)
    if order_number.startswith("hang"):
        print("Read blend: template.blend", flush=True)
        time.sleep(60)
    print("Read blend: template.blend", flush=True)
    if order_number.startswith("error"):
        response = StabilityCheckResponse(order_number, error="ValueError: target unknown")
    else:
        response = StabilityCheckResponse(order_number, movements=MOVEMENTS)
    sys.stdout.write("Fra:240 " + encode_response(response))
    sys.stdout.flush()
"""


@pytest.fixture
def fake_blender(tmp_path: Path) -> Path:
    """An executable that replaces Blender and records its starts in `starts.txt`."""
    worker_script = tmp_path / "fake_worker.py"
    worker_script.write_text(f"MOVEMENTS = {MOVEMENTS!r}\n" + FAKE_WORKER)
    src_dir = Path(__file__).parents[3] / "src"
    executable = tmp_path / "blender"
    executable.write_text(
        f'#!/bin/sh\nPYTHONPATH="{src_dir}" exec "{sys.executable}" "{worker_script}" "{tmp_path / "starts.txt"}"\n'
    )
    executable.chmod(executable.stat().st_mode | stat.S_IEXEC)
    return executable


def number_of_starts(fake_blender: Path) -> int:
    """Returns how often the fake Blender was started."""
    starts_file = fake_blender.parent / "starts.txt"
    return len(starts_file.read_text().splitlines()) if starts_file.exists() else 0


@pytest.fixture(scope="module")
def order() -> Order:
    """The first order of `5_bed-bpp.json`."""
    return load_order_sequence(getPathToExampleData() / "5_bed-bpp.json")[0]


@pytest.fixture(scope="module")
def packing_plan(order: Order) -> PackingPlan:
    """The packing plan of the first order of `packing_plan_5-bed-bpp.json`."""
    packing_plans = load_packing_plan_sequence(getPathToExampleData() / "packing_plan_5-bed-bpp.json")
    return next(plan for plan in packing_plans if plan.id == order.id)


def with_id(packing_plan: PackingPlan, packing_plan_id: str) -> PackingPlan:
    """Returns a copy of the packing plan with another ID, which controls the behavior of the fake Blender."""
    return dataclasses.replace(packing_plan, id=packing_plan_id)


def test_run_stability_check(fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan) -> None:
    """Tests whether the movements are returned and the output of Blender before the response is skipped."""
    worker = BlenderWorker(fake_blender)
    try:
        assert worker.run_stability_check(order, packing_plan, tmp_path, colors={}) == MOVEMENTS
    finally:
        worker.close()


def test_blender_is_started_once_for_several_checks(
    fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan
) -> None:
    """Tests whether Blender is started with the first check and kept open for the next ones."""
    worker = BlenderWorker(fake_blender)
    assert number_of_starts(fake_blender) == 0
    try:
        for _ in range(3):
            worker.run_stability_check(order, packing_plan, tmp_path, colors={})
    finally:
        worker.close()

    assert number_of_starts(fake_blender) == 1


def test_error_in_blender_keeps_the_instance(
    fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan
) -> None:
    """Tests whether a failed check raises an error, but Blender stays open for the next check."""
    worker = BlenderWorker(fake_blender)
    try:
        with pytest.raises(BlenderWorkerError, match="target unknown"):
            worker.run_stability_check(order, with_id(packing_plan, "error-1"), tmp_path, colors={})
        assert worker.run_stability_check(order, packing_plan, tmp_path, colors={}) == MOVEMENTS
    finally:
        worker.close()

    assert number_of_starts(fake_blender) == 1


def test_crash_of_blender_restarts_the_instance(
    fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan
) -> None:
    """Tests whether a crash raises an error for that check and Blender is started again for the next check."""
    worker = BlenderWorker(fake_blender)
    try:
        with pytest.raises(BlenderWorkerError, match="ended with code 3 during the stability check of crash-1"):
            worker.run_stability_check(order, with_id(packing_plan, "crash-1"), tmp_path, colors={})
        assert worker.run_stability_check(order, packing_plan, tmp_path, colors={}) == MOVEMENTS
    finally:
        worker.close()

    assert number_of_starts(fake_blender) == 2


def test_close_ends_blender(fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan) -> None:
    """Tests whether closing ends the Blender instance and can be repeated."""
    worker = BlenderWorker(fake_blender)
    worker.run_stability_check(order, packing_plan, tmp_path, colors={})
    process = worker._process

    worker.close()
    worker.close()

    assert process.poll() == 0


def test_pool_starts_at_most_one_instance_per_worker(
    fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan
) -> None:
    """Tests whether the pool runs the checks of several threads with at most as many instances as workers."""
    number_of_workers = 2
    packing_plans = [with_id(packing_plan, f"plan-{index}") for index in range(6)]

    with BlenderWorkerPool(fake_blender, number_of_workers) as pool:
        run_check = partial(pool.run_stability_check, order, output_dir=tmp_path, colors={})
        with ThreadPoolExecutor(max_workers=number_of_workers) as executor:
            results = list(executor.map(run_check, packing_plans))

        processes = [worker._process for worker in pool._workers]

    assert results == [MOVEMENTS] * 6
    assert number_of_starts(fake_blender) <= number_of_workers
    assert all(process is None or process.poll() == 0 for process in processes)


def test_pool_starts_no_instance_without_checks(fake_blender: Path) -> None:
    """Tests whether Blender is only started when it is needed."""
    with BlenderWorkerPool(fake_blender, number_of_workers=3):
        pass

    assert number_of_starts(fake_blender) == 0


def test_timeout_kills_and_restarts_blender(
    fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan
) -> None:
    """Tests whether a hanging check fails after the timeout, Blender is killed and started again for the next check."""
    worker = BlenderWorker(fake_blender, timeout_seconds=1.0)
    try:
        start_time = time.monotonic()
        with pytest.raises(BlenderWorkerError, match="hang-1 took longer than 1.0 seconds"):
            worker.run_stability_check(order, with_id(packing_plan, "hang-1"), tmp_path, colors={})
        assert time.monotonic() - start_time < 10
        assert worker._process is None

        assert worker.run_stability_check(order, packing_plan, tmp_path, colors={}) == MOVEMENTS
    finally:
        worker.close()

    assert number_of_starts(fake_blender) == 2


def test_timeout_is_per_check(fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan) -> None:
    """Tests whether the timeout applies to every check on its own, not to all checks of an instance together."""
    worker = BlenderWorker(fake_blender, timeout_seconds=1.0)
    try:
        for _ in range(3):
            assert worker.run_stability_check(order, packing_plan, tmp_path, colors={}) == MOVEMENTS
            time.sleep(0.5)
    finally:
        worker.close()

    assert number_of_starts(fake_blender) == 1


def test_pool_passes_its_settings_to_its_instances(fake_blender: Path) -> None:
    """Tests whether the template, the script and the timeout of the pool are used by every Blender instance."""
    with BlenderWorkerPool(
        fake_blender,
        number_of_workers=2,
        template_path=Path("template.blend"),
        worker_script_path=Path("worker.py"),
        timeout_seconds=7.5,
    ) as pool:
        assert [worker._timeout_seconds for worker in pool._workers] == [7.5, 7.5]
        assert [worker._command[2:5] for worker in pool._workers] == [["template.blend", "--python", "worker.py"]] * 2
