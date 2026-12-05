"""Deterministic Visual Regression Adapter using Pillow (Milestone 7)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops

from config.settings import STORAGE_DIR


@dataclass
class VisualDiffResult:
    passed: bool
    diff_percent: float
    baseline_path: str
    current_path: str
    diff_image_path: str = ""
    message: str = ""


class VisualRegressionAdapter:
    """Manages approved screenshot baselines and deterministic pixel comparison."""

    def __init__(self, baselines_dir: Path | None = None) -> None:
        self.baselines_dir = baselines_dir or (STORAGE_DIR / "baselines")
        self.baselines_dir.mkdir(parents=True, exist_ok=True)

    def approve_baseline(self, name: str, screenshot_path: Path) -> Path:
        dest = self.baselines_dir / f"{name}.png"
        shutil.copyfile(screenshot_path, dest)
        return dest

    def compare(
        self,
        name: str,
        current_path: Path,
        threshold_percent: float = 1.0,
        ignore_box: tuple[int, int, int, int] | None = None,
    ) -> VisualDiffResult:
        baseline = self.baselines_dir / f"{name}.png"
        if not baseline.exists():
            return VisualDiffResult(
                passed=False,
                diff_percent=100.0,
                baseline_path=str(baseline),
                current_path=str(current_path),
                message="No approved baseline found; approve baseline explicitly first.",
            )

        img_a = Image.open(baseline).convert("RGB")
        img_b = Image.open(current_path).convert("RGB")
        if img_a.size != img_b.size:
            img_b = img_b.resize(img_a.size)

        if ignore_box is not None:
            from PIL import ImageDraw

            for im in (img_a, img_b):
                ImageDraw.Draw(im).rectangle(ignore_box, fill=(0, 0, 0))

        diff = ImageChops.difference(img_a, img_b)
        hist = diff.convert("L").histogram()
        # Pixels with channel diff > 10 count as changed
        total_px = img_a.size[0] * img_a.size[1]
        unchanged_px = sum(hist[:11])
        changed_px = max(0, total_px - unchanged_px)
        diff_pct = round((changed_px / max(1, total_px)) * 100.0, 3)

        diff_out = ""
        if diff_pct > threshold_percent:
            diff_file = current_path.with_name(f"{current_path.stem}_diff.png")
            diff.save(diff_file)
            diff_out = str(diff_file)

        return VisualDiffResult(
            passed=(diff_pct <= threshold_percent),
            diff_percent=diff_pct,
            baseline_path=str(baseline),
            current_path=str(current_path),
            diff_image_path=diff_out,
            message="Visual match within threshold" if diff_pct <= threshold_percent else f"Visual diff {diff_pct}% > {threshold_percent}%",
        )
