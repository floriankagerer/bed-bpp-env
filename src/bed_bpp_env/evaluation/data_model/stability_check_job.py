from dataclasses import dataclass
from pathlib import Path
from typing import Self


@dataclass(frozen=True)
class StabilityCheckJob:
    """A stability check of a packing plan that is run in Blender."""

    order_number: str
    """The ID of the order."""
    target_name: str
    """The name of the palletizing target, e.g., "euro-pallet"."""
    serialized_actions: list[dict]
    """The serialized actions of the packing plan."""
    item_custom_color_name_map: dict[str, str]
    """Contains which item has which custom color name."""
    output_dir: Path
    """The directory where the results are stored."""
    render_scene: bool
    """Indicates whether the first and the last frame are rendered and stored on disk."""

    def to_dict(self) -> dict:
        """Converts the job to a dictionary that can be serialized as JSON."""
        return {
            "order_number": self.order_number,
            "target_name": self.target_name,
            "serialized_actions": self.serialized_actions,
            "item_custom_color_name_map": self.item_custom_color_name_map,
            "output_dir": self.output_dir.as_posix(),
            "render_scene": self.render_scene,
        }

    @classmethod
    def from_dict(cls, serialized: dict) -> Self:
        """Creates the job from a dictionary that was created by `to_dict`."""
        return cls(**{**serialized, "output_dir": Path(serialized["output_dir"])})
