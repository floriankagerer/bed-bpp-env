"""Tests the module `coloring` of the Blender evaluation."""

from pathlib import Path

from bed_bpp_env.evaluation.blender.coloring import load_color_database
from bed_bpp_env.io_utils import load_order_sequence
from bed_bpp_env.utils import getPathToExampleData


def test_load_color_database() -> None:
    """Tests whether the color database of `5_bed-bpp.json` contains the colors of all orders."""
    order_sequence_path = getPathToExampleData() / "5_bed-bpp.json"

    color_database = load_color_database(order_sequence_path)

    order_ids = [order.id for order in load_order_sequence(order_sequence_path)]
    assert sorted(color_database) == sorted(order_ids)


def test_load_color_database_uses_only_the_file_name() -> None:
    """Tests whether the database is found by the file name of the order sequence, regardless of its folder."""
    assert load_color_database(Path("any/folder/5_bed-bpp.json")) == load_color_database(
        getPathToExampleData() / "5_bed-bpp.json"
    )
