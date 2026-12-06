"""Step 5: check each candidate so a bad coach image never reaches the video stage.

Four checks (character/PLAN.md, step 5): one person, full body in frame,
standing upright facing the camera, plain background. A fifth, a symmetric
look, needs a vision model and lives in symmetry.py. The pose detector is
behind a small interface so tests can use a fake one.

The checks only pass or fail. A stance score (0..1) ranks the images that pass:
how close the pose is to the neutral start pose (facing the camera, left/right
symmetric, feet apart, arms down). Symmetry matters because left/right moves
are made by mirroring video.
"""

from __future__ import annotations

import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, Sequence

import cv2
import numpy as np

from justdance.schemas.character import ImageChecks

from .config import ChecksConfig

# mediapipe pose landmark indices
NOSE = 0
L_SHOULDER, R_SHOULDER = 11, 12
L_ELBOW, R_ELBOW = 13, 14
L_WRIST, R_WRIST = 15, 16
L_HIP, R_HIP = 23, 24
L_KNEE, R_KNEE = 25, 26
L_ANKLE, R_ANKLE = 27, 28
MIRROR_PAIRS = [
    (L_SHOULDER, R_SHOULDER),
    (L_ELBOW, R_ELBOW),
    (L_WRIST, R_WRIST),
    (L_HIP, R_HIP),
    (L_KNEE, R_KNEE),
    (L_ANKLE, R_ANKLE),
]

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


def _ramp(value: float, zero_at: float, one_at: float) -> float:
    """0 at zero_at, 1 at one_at, linear between, clamped."""
    t = (value - zero_at) / (one_at - zero_at)
    return max(0.0, min(1.0, t))


def stance_scores(pose: Pose) -> dict[str, float]:
    """Per-part closeness to the neutral stance, each 0..1 (1 = ideal).

    Ratios use the torso length or hip width, so they do not depend on image size.
    """
    ls, rs, lh, rh = pose[L_SHOULDER], pose[R_SHOULDER], pose[L_HIP], pose[R_HIP]
    shoulder_x, shoulder_y = (ls.x + rs.x) / 2, (ls.y + rs.y) / 2
    hip_x, hip_y = (lh.x + rh.x) / 2, (lh.y + rh.y) / 2
    torso = hip_y - shoulder_y
    if torso <= 0:
        return {"facing": 0.0, "head": 0.0, "symmetry": 0.0, "feet_apart": 0.0, "arms_down": 0.0}
    shoulder_w = abs(ls.x - rs.x)
    hip_w = lh.x - rh.x  # signed: crossed legs flip the sign of the ankle spread below

    # body square to the camera: wide shoulders for the torso length
    # (mediapipe gives about 0.38 for a frontal body; a 3/4 turn drops toward 0.25)
    facing = _ramp(shoulder_w / torso, 0.25, 0.38)
    # head turned or tilted: nose off the shoulder midline
    head = 1 - _ramp(abs(pose[NOSE].x - shoulder_x) / max(shoulder_w, 1e-6), 0.05, 0.35)
    # left/right mirror: each pair equally far from the midline and at the same height
    errors = [
        (abs((pose[a].x - hip_x) + (pose[b].x - hip_x)) + abs(pose[a].y - pose[b].y)) / torso
        for a, b in MIRROR_PAIRS
    ]
    symmetry = 1 - _ramp(sum(errors) / len(errors), 0.05, 0.3)
    # feet apart, same side as their hip: about 1-2.5 hip widths
    if abs(hip_w) < 1e-6:
        feet_apart = 0.0
    else:
        spread = (pose[L_ANKLE].x - pose[R_ANKLE].x) / hip_w
        feet_apart = min(_ramp(spread, 0.3, 1.0), 1 - _ramp(spread, 2.5, 4.0))
    # wrists hang below the elbows, around hip height
    arms_down = sum(
        _ramp((pose[w].y - shoulder_y) / torso, 0.5, 0.85) for w in (L_WRIST, R_WRIST)
    ) / 2
    return {"facing": facing, "head": head, "symmetry": symmetry, "feet_apart": feet_apart, "arms_down": arms_down}


def stance_score(pose: Pose) -> float:
    parts = stance_scores(pose)
    return sum(parts.values()) / len(parts)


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


@dataclass
class Assessment:
    checks: ImageChecks
    stance: float  # 0..1, ranks images that pass; 0 when there is not exactly one person
    stance_parts: dict[str, float] = field(default_factory=dict)
    one_sided: list[str] = field(default_factory=list)  # from the symmetry check, if it ran
    symmetry_checked: bool = False

    @property
    def rank(self) -> tuple[int, float]:
        """Sort key: more checks passed first, then the closer stance."""
        return (self.checks.score, self.stance)


def assess_image(image_path: Path, detector: PoseDetector, config: ChecksConfig) -> Assessment:
    poses = detector.detect(image_path)
    pose = poses[0] if len(poses) == 1 else None
    checks = ImageChecks(
        one_person=len(poses) == 1,
        full_body=bool(pose) and full_body(pose, config.min_visibility),
        upright=bool(pose) and upright_facing_camera(pose),
        plain_background=background_edge_share(image_path, pose) <= config.max_background_edges,
        symmetric_look=pose is not None,  # until the vision check (symmetry.py) says otherwise
    )
    parts = stance_scores(pose) if pose else {}
    stance = sum(parts.values()) / len(parts) if parts else 0.0
    return Assessment(checks=checks, stance=stance, stance_parts=parts)


def check_image(image_path: Path, detector: PoseDetector, config: ChecksConfig) -> ImageChecks:
    return assess_image(image_path, detector, config).checks
