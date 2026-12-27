"""Low-cost screen-change filter used by the optional watch mode."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO


@dataclass
class ScreenChangeDetector:
    width: int = 96
    height: int = 54
    pixel_threshold: int = 18
    changed_fraction: float = 0.09
    motion_threshold: float = 0.005
    debounce_frames: int = 2
    baseline: tuple[int, ...] | None = None
    previous: tuple[int, ...] | None = None
    pending: int = 0
    last_fraction: float = 0.0
    last_motion_fraction: float = 0.0

    def observe(self, grid: tuple[int, ...]) -> bool:
        if len(grid) != self.width * self.height:
            raise ValueError("grid size does not match detector dimensions")
        if self.baseline is None:
            self.baseline = grid
            self.previous = grid
            return False
        changed = sum(abs(a - b) >= self.pixel_threshold for a, b in zip(self.baseline, grid))
        self.last_fraction = changed / len(grid)
        previous = self.previous if self.previous is not None else self.baseline
        moving = sum(abs(a - b) >= self.pixel_threshold for a, b in zip(previous, grid))
        self.last_motion_fraction = moving / len(grid)
        self.previous = grid
        significant = self.last_fraction >= self.changed_fraction
        if not significant:
            self.pending = 0
        elif self.last_motion_fraction <= self.motion_threshold:
            self.pending += 1
        else:
            # A changed screen is still animating. Start a fresh debounce window
            # and only accept it after the following frame is nearly unchanged.
            self.pending = 1
        if self.pending < self.debounce_frames:
            return False
        self.baseline = grid
        self.pending = 0
        return True


def frame_grid(jpeg: bytes, width: int = 96, height: int = 54) -> tuple[int, ...]:
    """Decode a screenshot into a tiny grayscale grid; cursor movement stays sub-threshold."""
    from PIL import Image
    with Image.open(BytesIO(jpeg)) as image:
        small = image.convert("L").resize((width, height), Image.Resampling.BILINEAR)
        return tuple(small.getdata())
