"""Step 5: check each candidate so a bad coach image never reaches the video stage.

Four checks (character/PLAN.md, step 5): one person, full body in frame,
standing upright facing the camera, plain background. The pose detector is
behind a small interface so tests can use a fake one.
"""

from __future__ import annotations

import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, Sequence

import cv2
import numpy as np

from justdance.schemas.character import ImageChecks

from .config import ChecksConfig

# mediapipe pose landmark indices
NOSE = 0
L_SHOULDER, R_SHOULDER = 11, 12
L_HIP, R_HIP = 23, 24
L_ANKLE, R_ANKLE = 27, 28

EDGE_MARGIN = 0.01  # a landmark this close to the image border counts as cut off


@dataclass
class Landmark:
    x: float  # 0..1, left to right
    y: float  # 0..1, top to bottom
    visibility: float


Pose = Sequence[Landmark]


class PoseDetector(Protocol):
    def detect(self, image_path: Path) -> list[Pose]: ...


class MediapipePoseDetector:
    """mediapipe's pose landmarker. Downloads its model file on first use."""

    def __init__(self, config: ChecksConfig):
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        model_path = Path(config.pose_model_path)
        if not model_path.exists():
            model_path.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(config.pose_model_url, model_path)

        options = vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.IMAGE,
            num_poses=2,  # so a second person can be noticed
        )
        self._landmarker = vision.PoseLandmarker.create_from_options(options)

    def detect(self, image_path: Path) -> list[Pose]:
        import mediapipe as mp

        result = self._landmarker.detect(mp.Image.create_from_file(str(image_path)))
        return [
            [Landmark(lm.x, lm.y, lm.visibility if lm.visibility is not None else 0.0) for lm in pose]
            for pose in result.pose_landmarks
        ]


def _in_frame(lm: Landmark, min_visibility: float) -> bool:
    return (
        lm.visibility >= min_visibility
        and EDGE_MARGIN <= lm.x <= 1 - EDGE_MARGIN
        and EDGE_MARGIN <= lm.y <= 1 - EDGE_MARGIN
    )


def full_body(pose: Pose, min_visibility: float) -> bool:
    return all(_in_frame(pose[i], min_visibility) for i in (NOSE, L_ANKLE, R_ANKLE))


def upright_facing_camera(pose: Pose) -> bool:
    ls, rs, lh, rh = pose[L_SHOULDER], pose[R_SHOULDER], pose[L_HIP], pose[R_HIP]
    la, ra = pose[L_ANKLE], pose[R_ANKLE]
    shoulder_y, hip_y, ankle_y = (ls.y + rs.y) / 2, (lh.y + rh.y) / 2, (la.y + ra.y) / 2
    shoulder_x, hip_x = (ls.x + rs.x) / 2, (lh.x + rh.x) / 2

    torso = hip_y - shoulder_y
    if not (pose[NOSE].y < shoulder_y < hip_y < ankle_y) or torso <= 0:
        return False  # not head-over-shoulders-over-hips-over-feet: lying, sitting, upside down
    if abs(shoulder_x - hip_x) / torso > 0.35:
        return False  # torso leans too far
    if abs(ls.y - rs.y) / torso > 0.2:
        return False  # shoulders not level
    if abs(ls.x - rs.x) / torso < 0.35:
        return False  # shoulders too narrow: turned sideways
    if (ankle_y - hip_y) / torso < 1.2:
        return False  # legs too short for the torso: sitting or crouching
    return True


def background_edge_share(image_path: Path, pose: Pose | None) -> float:
    """Share of edge pixels outside the person. Low = plain background."""
    gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise ValueError(f"cannot read image {image_path}")
    edges = cv2.Canny(gray, 100, 200) > 0
    mask = np.ones_like(edges, dtype=bool)
    if pose:
        h, w = gray.shape
        xs, ys = [lm.x for lm in pose], [lm.y for lm in pose]
        pad_x, pad_y = 0.12, 0.08  # landmarks sit inside the body; pad for hair, clothes, hands
        x0, x1 = int(max(0, min(xs) - pad_x) * w), int(min(1, max(xs) + pad_x) * w)
        y0, y1 = int(max(0, min(ys) - pad_y) * h), int(min(1, max(ys) + pad_y) * h)
        mask[y0:y1, x0:x1] = False
    if not mask.any():
        return 0.0
    return float(edges[mask].mean())


def check_image(image_path: Path, detector: PoseDetector, config: ChecksConfig) -> ImageChecks:
    poses = detector.detect(image_path)
    pose = poses[0] if len(poses) == 1 else None
    return ImageChecks(
        one_person=len(poses) == 1,
        full_body=bool(pose) and full_body(pose, config.min_visibility),
        upright=bool(pose) and upright_facing_camera(pose),
        plain_background=background_edge_share(image_path, pose) <= config.max_background_edges,
    )
