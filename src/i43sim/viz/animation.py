"""2D top-down animation of the section, exported to MP4.

Responsibility: draw the road (lanes per cell, key points) and vehicles as rectangles
coloured by type, frame per recorded tick, and write an MP4 with Matplotlib's
``FFMpegWriter`` (requires ffmpeg on PATH).
"""

from __future__ import annotations

from pathlib import Path


def render_animation(
    run_directory: Path,
    output_file: Path,
    t_from_s: float | None = None,
    t_to_s: float | None = None,
    fps: int = 10,
) -> Path:
    """Render the run in ``run_directory`` into ``output_file`` (MP4) and return its path."""
    raise NotImplementedError
