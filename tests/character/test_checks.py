from justdance.character.checks import (
    L_ANKLE,
    L_HIP,
    R_ANKLE,
    R_HIP,
    L_WRIST,
    NOSE,
    R_SHOULDER,
    assess_image,
    background_edge_share,
    check_image,
    full_body,
    stance_score,
    stance_scores,
    upright_facing_camera,
)
from justdance.character.config import ChecksConfig

from .conftest import FakeDetector, standing_pose, write_busy_image, write_plain_image

CFG = ChecksConfig()


def test_standing_pose_passes():
    pose = standing_pose()
    assert full_body(pose, CFG.min_visibility)
    assert upright_facing_camera(pose)


def test_feet_cut_off_fails_full_body():
    assert not full_body(standing_pose({L_ANKLE: (0.46, 1.03, 0.2), R_ANKLE: (0.54, 1.03, 0.2)}), CFG.min_visibility)


def test_ankle_on_the_border_fails_full_body():
    assert not full_body(standing_pose({R_ANKLE: (0.54, 0.999, 0.9)}), CFG.min_visibility)


def test_sitting_fails_upright():
    # hips dropped close to the feet: legs too short for the torso
    sitting = standing_pose({L_HIP: (0.45, 0.75, 0.9), R_HIP: (0.55, 0.75, 0.9)})
    assert not upright_facing_camera(sitting)


def test_turned_sideways_fails_upright():
    sideways = standing_pose({R_SHOULDER: (0.44, 0.30, 0.9)})
    assert not upright_facing_camera(sideways)


def test_leaning_fails_upright():
    leaning = standing_pose({L_HIP: (0.62, 0.55, 0.9), R_HIP: (0.72, 0.55, 0.9)})
    assert not upright_facing_camera(leaning)


def test_background_plain_vs_busy(tmp_path):
    plain, busy = tmp_path / "plain.png", tmp_path / "busy.png"
    write_plain_image(plain)
    write_busy_image(busy)
    assert background_edge_share(plain, standing_pose()) == 0.0
    assert background_edge_share(busy, standing_pose()) > CFG.max_background_edges


def test_check_image_two_people(tmp_path):
    path = tmp_path / "two.png"
    write_plain_image(path)
    checks = check_image(path, FakeDetector({"two.png": [standing_pose(), standing_pose()]}), CFG)
    assert not checks.one_person and not checks.full_body and not checks.passed


def test_check_image_nobody(tmp_path):
    path = tmp_path / "empty.png"
    write_plain_image(path)
    checks = check_image(path, FakeDetector({"empty.png": []}), CFG)
    assert checks.score == 1  # only the background passes
    assert not checks.passed


def test_check_image_good(tmp_path):
    path = tmp_path / "good.png"
    write_plain_image(path)
    assert check_image(path, FakeDetector(), CFG).passed


def test_neutral_stance_scores_near_one():
    assert stance_score(standing_pose()) > 0.95


def test_crossed_legs_lower_the_stance_score():
    crossed = standing_pose({L_ANKLE: (0.53, 0.92, 0.95), R_ANKLE: (0.47, 0.92, 0.95)})
    assert stance_scores(crossed)["feet_apart"] == 0.0
    assert stance_score(crossed) < stance_score(standing_pose())


def test_head_turned_lowers_the_stance_score():
    turned = standing_pose({NOSE: (0.56, 0.15, 0.99)})
    assert stance_scores(turned)["head"] < 0.3
    assert stance_score(turned) < stance_score(standing_pose())


def test_one_arm_raised_lowers_symmetry_and_arms_down():
    raised = standing_pose({L_WRIST: (0.38, 0.20, 0.99)})
    parts = stance_scores(raised)
    assert parts["arms_down"] < 1.0
    assert parts["symmetry"] < 1.0
    assert stance_score(raised) < stance_score(standing_pose())


def test_assess_image_gives_zero_stance_without_one_person(tmp_path):
    path = tmp_path / "x.png"
    write_plain_image(path)
    result = assess_image(path, FakeDetector({"x.png": []}), CFG)
    assert result.stance == 0.0
    assert not result.checks.passed
