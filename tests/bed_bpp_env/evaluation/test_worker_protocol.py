"""Tests the module `worker_protocol` of the Blender evaluation."""

from bed_bpp_env.evaluation.blender.worker_protocol import (
    RESPONSE_PREFIX,
    decode_job,
    decode_response,
    encode_job,
    encode_response,
)


def test_job_round_trip() -> None:
    """Tests whether a job is a single line and is decoded to its arguments."""
    arguments = {
        "order_number": "00100004",
        "target_name": "euro-pallet",
        "serialized_actions": [{"item": {"id": "1"}, "flb_coordinates": [0, 0, 0], "orientation": 0}],
        "item_custom_color_name_map": {"1": "red"},
        "output_dir": "output/evaluation",
        "render_scene": True,
    }

    line = encode_job(**arguments)

    assert line.endswith("\n")
    assert line.count("\n") == 1
    assert decode_job(line) == arguments


def test_response_round_trip() -> None:
    """Tests whether a successful and a failed response are decoded."""
    movements = {"mean_z-movements/m": 0.1, "max_z-movements/m": 0.2}

    assert decode_response(encode_response("00100004", movements=movements)) == {
        "order_number": "00100004",
        "movements": movements,
        "error": None,
    }
    assert decode_response(encode_response("00100004", error="Traceback ...\nValueError")) == {
        "order_number": "00100004",
        "movements": None,
        "error": "Traceback ...\nValueError",
    }


def test_decode_response_ignores_other_output() -> None:
    """Tests whether lines of Blender that are not marked are no response."""
    assert decode_response("Read blend: template.blend\n") is None
    assert decode_response("\n") is None


def test_decode_response_after_other_output_on_the_same_line() -> None:
    """Tests whether a response is found if Blender wrote something without a newline before it."""
    line = "Fra:240 Mem:12M " + encode_response("00100004", movements={"max_z-movements/m": 0.0})

    assert decode_response(line)["order_number"] == "00100004"
    assert RESPONSE_PREFIX in line
