"""
This module defines how the Python process and a long-running Blender instance communicate.

The Python process writes one job per line to the stdin of Blender, and Blender answers with one response per line on
its stdout. Since Blender writes its own messages to stdout as well, a response line is marked with `RESPONSE_PREFIX`.
Jobs and responses are encoded as JSON. This module must not import `bpy`, since it is used on both sides.
"""

import json

RESPONSE_PREFIX = "BED_BPP_STABILITY_CHECK_RESPONSE "
"""Marks a line on the stdout of Blender as response to a job."""


def encode_job(
    order_number: str,
    target_name: str,
    serialized_actions: list[dict],
    item_custom_color_name_map: dict[str, str],
    output_dir: str,
    render_scene: bool,
) -> str:
    """
    Encodes a stability check as a single line that is sent to Blender.

    Args:
        order_number (str): The ID of the order.
        target_name (str): The name of the palletizing target, e.g., "euro-pallet".
        serialized_actions (list[dict]): The serialized actions of the packing plan.
        item_custom_color_name_map (dict[str, str]): Contains which item has which custom color name.
        output_dir (str): The directory where the results are stored.
        render_scene (bool): Indicates whether the first and the last frame are rendered.

    Returns:
        str: The job as JSON, terminated by a newline.
    """
    job = {
        "order_number": order_number,
        "target_name": target_name,
        "serialized_actions": serialized_actions,
        "item_custom_color_name_map": item_custom_color_name_map,
        "output_dir": output_dir,
        "render_scene": render_scene,
    }
    return json.dumps(job) + "\n"


def decode_job(line: str) -> dict:
    """
    Decodes a line that was encoded by `encode_job`.

    Args:
        line (str): The line that contains the job.

    Returns:
        dict: The job with the names of the arguments of `encode_job` as keys.
    """
    return json.loads(line)


def encode_response(order_number: str, movements: dict[str, float] | None = None, error: str | None = None) -> str:
    """
    Encodes the response to a job as a single marked line. Either `movements` or `error` is given.

    Args:
        order_number (str): The ID of the order.
        movements (dict[str, float] | None): The movements of the items in z-direction if the check succeeded.
        error (str | None): The description of the error if the check failed.

    Returns:
        str: The marked response, terminated by a newline.
    """
    response = {"order_number": order_number, "movements": movements, "error": error}
    return RESPONSE_PREFIX + json.dumps(response) + "\n"


def decode_response(line: str) -> dict | None:
    """
    Decodes a line from the stdout of Blender.

    Args:
        line (str): A line from the stdout of Blender.

    Returns:
        dict | None: The response with the keys `order_number`, `movements` and `error`, or `None` if the line is not a
            response, e.g., a message of Blender. The marker may be preceded by other output on the same line.
    """
    position = line.find(RESPONSE_PREFIX)
    if position == -1:
        return None
    return json.loads(line[position + len(RESPONSE_PREFIX) :])
