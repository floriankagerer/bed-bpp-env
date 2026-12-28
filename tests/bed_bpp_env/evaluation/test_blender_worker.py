"""
Tests the module `blender_worker` of the Blender evaluation.

Instead of Blender, a fake executable is started that speaks the same protocol: it answers every job with fixed
movements, answers orders whose ID starts with "error" with an error, ends with exit code 3 for orders whose ID starts
with "crash", and hangs for orders whose ID starts with "hang". The fake records in a file when it is started, with the
arguments it was given, and when it ends cleanly, i.e., when its input is closed. The tests assert on these records, so
they do not need to look into the objects under test.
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

def record(event):
    with open(sys.argv[1], "a") as events:
        events.write(event + "\\n")


record("started " + "|".join(sys.argv[2:]))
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
record("stopped")
"""


@pytest.fixture
def fake_blender(tmp_path: Path) -> Path:
    """An executable that replaces Blender and records its starts and stops in `events.txt`."""
    worker_script = tmp_path / "fake_worker.py"
    worker_script.write_text(f"MOVEMENTS = {MOVEMENTS!r}\n" + FAKE_WORKER)
    src_dir = Path(__file__).parents[3] / "src"
    executable = tmp_path / "blender"
    events_file = tmp_path / "events.txt"
    command = f'PYTHONPATH="{src_dir}" exec "{sys.executable}" "{worker_script}" "{events_file}" "$@"'
    executable.write_text(f"#!/bin/sh\n{command}\n")
    executable.chmod(executable.stat().st_mode | stat.S_IEXEC)
    return executable


def events(fake_blender: Path) -> list[str]:
    """Returns what the fake Blender recorded, in the order of the events."""
    events_file = fake_blender.parent / "events.txt"
    return events_file.read_text().splitlines() if events_file.exists() else []


def number_of_starts(fake_blender: Path) -> int:
    """Returns how often the fake Blender was started."""
    return sum(event.startswith("started") for event in events(fake_blender))


def number_of_stops(fake_blender: Path) -> int:
    """Returns how often the fake Blender ended cleanly, i.e., was not killed."""
    return events(fake_blender).count("stopped")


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
    """Tests whether closing ends the Blender instance cleanly, and whether it can be repeated."""
    worker = BlenderWorker(fake_blender)
    worker.run_stability_check(order, packing_plan, tmp_path, colors={})
    assert number_of_stops(fake_blender) == 0

    worker.close()
    worker.close()

    assert events(fake_blender)[-1] == "stopped"
    assert number_of_starts(fake_blender) == number_of_stops(fake_blender) == 1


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
        assert number_of_stops(fake_blender) == 0

    assert results == [MOVEMENTS] * 6
    assert 1 <= number_of_starts(fake_blender) <= number_of_workers
    assert number_of_stops(fake_blender) == number_of_starts(fake_blender)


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

        assert worker.run_stability_check(order, packing_plan, tmp_path, colors={}) == MOVEMENTS
    finally:
        worker.close()

    # the first instance was killed, so only the second one ended cleanly
    assert number_of_starts(fake_blender) == 2
    assert number_of_stops(fake_blender) == 1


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


def test_pool_passes_the_template_and_the_script_to_blender(
    fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan
) -> None:
    """Tests whether Blender is started in background with the template, the worker script and the template again."""
    with BlenderWorkerPool(
        fake_blender,
        number_of_workers=1,
        template_path=Path("template.blend"),
        worker_script_path=Path("worker.py"),
    ) as pool:
        pool.run_stability_check(order, packing_plan, tmp_path, colors={})

    expected_arguments = ["-b", "template.blend", "--python", "worker.py", "--python-use-system-env", "--"]
    expected_arguments.append("template.blend")
    assert events(fake_blender)[0] == "started " + "|".join(expected_arguments)


def test_pool_passes_the_timeout_to_every_instance(
    fake_blender: Path, tmp_path: Path, order: Order, packing_plan: PackingPlan
) -> None:
    """Tests whether a check on any of the instances of a pool is stopped after the timeout of the pool."""
    with BlenderWorkerPool(fake_blender, number_of_workers=2, timeout_seconds=1.0) as pool:
        for index in range(2):
            with pytest.raises(BlenderWorkerError, match="took longer than 1.0 seconds"):
                pool.run_stability_check(order, with_id(packing_plan, f"hang-{index}"), tmp_path, colors={})
