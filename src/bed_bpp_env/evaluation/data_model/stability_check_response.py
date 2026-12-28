from dataclasses import asdict, dataclass
from typing import Self


@dataclass(frozen=True)
class StabilityCheckResponse:
    """The response of Blender to a stability check: either the movements of the items or an error."""

    order_number: str
    """The ID of the order."""
    movements: dict[str, float] | None = None
    """The mean and the maximum movement of the items in z-direction in meters if the check succeeded."""
    error: str | None = None
    """The description of the error if the check failed."""

    def to_dict(self) -> dict:
        """Converts the response to a dictionary that can be serialized as JSON."""
        return asdict(self)

    @classmethod
    def from_dict(cls, serialized: dict) -> Self:
        """Creates the response from a dictionary that was created by `to_dict`."""
        return cls(**serialized)
