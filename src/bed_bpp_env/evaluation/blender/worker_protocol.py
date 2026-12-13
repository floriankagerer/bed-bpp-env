"""
This module defines how the Python process and a long-running Blender instance communicate.

The Python process writes one job per line to the stdin of Blender, and Blender answers with one response per line on
its stdout. Since Blender writes its own messages to stdout as well, a response line is marked with `RESPONSE_PREFIX`.
Jobs and responses are encoded as JSON. This module must not import `bpy`, since it is used on both sides.
"""

import json

from bed_bpp_env.evaluation.data_model.stability_check_job import StabilityCheckJob
from bed_bpp_env.evaluation.data_model.stability_check_response import StabilityCheckResponse

RESPONSE_PREFIX = "BED_BPP_STABILITY_CHECK_RESPONSE "
"""Marks a line on the stdout of Blender as response to a job."""


def encode_job(job: StabilityCheckJob) -> str:
    """
    Encodes a stability check as a single line that is sent to Blender.

    Args:
        job (StabilityCheckJob): The stability check that is run.

    Returns:
        str: The job as JSON, terminated by a newline.
    """
    return json.dumps(job.to_dict()) + "\n"


def decode_job(line: str) -> StabilityCheckJob:
    """
    Decodes a line that was encoded by `encode_job`.

    Args:
        line (str): The line that contains the job.

    Returns:
        StabilityCheckJob: The stability check that is run.
    """
    return StabilityCheckJob.from_dict(json.loads(line))


def encode_response(response: StabilityCheckResponse) -> str:
    """
    Encodes the response to a job as a single marked line.

    Args:
        response (StabilityCheckResponse): The response to the job.

    Returns:
        str: The marked response, terminated by a newline.
    """
    return RESPONSE_PREFIX + json.dumps(response.to_dict()) + "\n"


def decode_response(line: str) -> StabilityCheckResponse | None:
    """
    Decodes a line from the stdout of Blender.

    Args:
        line (str): A line from the stdout of Blender.

    Returns:
        StabilityCheckResponse | None: The response, or `None` if the line is not a response, e.g., a message of
            Blender. The marker may be preceded by other output on the same line.
    """
    position = line.find(RESPONSE_PREFIX)
    if position == -1:
        return None
    return StabilityCheckResponse.from_dict(json.loads(line[position + len(RESPONSE_PREFIX) :]))
