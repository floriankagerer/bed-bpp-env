"""Tests the module `worker_protocol` of the Blender evaluation and the dataclasses of its messages."""

import json
from pathlib import Path

from bed_bpp_env.evaluation.blender.worker_protocol import (
    RESPONSE_PREFIX,
    decode_job,
    decode_response,
    encode_job,
    encode_response,
)
from bed_bpp_env.evaluation.data_model.stability_check_job import StabilityCheckJob
from bed_bpp_env.evaluation.data_model.stability_check_response import StabilityCheckResponse

JOB = StabilityCheckJob(
    order_number="00100004",
    target_name="euro-pallet",
    serialized_actions=[{"item": {"id": "1"}, "flb_coordinates": [0, 0, 0], "orientation": 0}],
    item_custom_color_name_map={"1": "red"},
    output_dir=Path("output/evaluation"),
    render_scene=True,
)
"""A stability check with all kinds of values."""


def test_job_round_trip() -> None:
    """Tests whether a job is a single line and is decoded to an equal job."""
    line = encode_job(JOB)

    assert line.endswith("\n")
    assert line.count("\n") == 1
    assert decode_job(line) == JOB


def test_job_is_serialized_as_json_with_a_path_as_string() -> None:
    """Tests whether the output directory is written as string, since a path is not JSON."""
    serialized = json.loads(encode_job(JOB))

    assert serialized["output_dir"] == "output/evaluation"
    assert set(serialized) == {
        "order_number",
        "target_name",
        "serialized_actions",
        "item_custom_color_name_map",
        "output_dir",
        "render_scene",
    }


def test_response_round_trip() -> None:
    """Tests whether a successful and a failed response are decoded to equal responses."""
    movements = {"mean_z-movements/m": 0.1, "max_z-movements/m": 0.2}
    successful = StabilityCheckResponse("00100004", movements=movements)
    failed = StabilityCheckResponse("00100004", error="Traceback ...\nValueError")

    assert decode_response(encode_response(successful)) == successful
    assert decode_response(encode_response(failed)) == failed
    assert successful.error is None
    assert failed.movements is None


def test_response_is_one_marked_line() -> None:
    """Tests whether a response is a single line that starts with the marker."""
    line = encode_response(StabilityCheckResponse("00100004", error="line 1\nline 2"))

    assert line.startswith(RESPONSE_PREFIX)
    assert line.count("\n") == 1


def test_decode_response_ignores_other_output() -> None:
    """Tests whether lines of Blender that are not marked are no response."""
    assert decode_response("Read blend: template.blend\n") is None
    assert decode_response("\n") is None


def test_decode_response_after_other_output_on_the_same_line() -> None:
    """Tests whether a response is found if Blender wrote something without a newline before it."""
    response = StabilityCheckResponse("00100004", movements={"max_z-movements/m": 0.0})
    line = "Fra:240 Mem:12M " + encode_response(response)

    assert decode_response(line) == response
