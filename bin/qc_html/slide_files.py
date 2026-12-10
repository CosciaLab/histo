"""Report inputs given as file lists on the command line."""

from __future__ import annotations

from pathlib import Path


def pair_profiles(paths: list[Path]) -> list[tuple[Path, Path]]:
    """`dfp1 ffp1 dfp2 ffp2 ...` -> [(dfp1, ffp1), (dfp2, ffp2), ...], in cycle order."""
    if len(paths) % 2:
        raise ValueError(f"--basic takes dark and flat profiles in pairs; got {len(paths)} path(s)")
    return list(zip(paths[::2], paths[1::2], strict=True))
