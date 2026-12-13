"""
This script keeps Blender open and runs one stability check after the other.

Run in combination with
`blender -b --python stability_check_worker.py --python-use-system-env -- <path to template.blend>`

The script reads the jobs from stdin, one per line, see `worker_protocol`. Before every job, the template is opened
again, so that every stability check starts from the same state as in a new Blender instance. The response is written
to stdout. The script, and thus Blender, ends when stdin is closed.
"""

import logging
import sys
import traceback
from pathlib import Path

import bpy  # type: ignore

from bed_bpp_env.evaluation.blender.scene_creation import run_stability_check_in_blender
from bed_bpp_env.evaluation.blender.worker_protocol import decode_job, encode_response
from bed_bpp_env.evaluation.data_model.stability_check_response import StabilityCheckResponse

logger = logging.getLogger(__name__)


def run_worker(template_path: Path) -> None:
    """
    Runs the stability checks that are read from stdin until stdin is closed.

    Args:
        template_path (Path): The path to the template Blender file that is opened before every stability check.
    """
    for line in sys.stdin:
        if not line.strip():
            continue

        job = decode_job(line)
        try:
            bpy.ops.wm.open_mainfile(filepath=str(template_path))
            movements = run_stability_check_in_blender(job)
            response = StabilityCheckResponse(job.order_number, movements=movements)
        except Exception:
            logger.exception(f"stability check of {job.order_number} failed")
            response = StabilityCheckResponse(job.order_number, error=traceback.format_exc())

        sys.stdout.write(encode_response(response))
        sys.stdout.flush()


# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #

if __name__ == "__main__":
    run_worker(Path(sys.argv[sys.argv.index("--") + 1]))
