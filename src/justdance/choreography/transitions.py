"""Semantic compatibility checks; these do not prove biomechanical feasibility."""
def compatible(outgoing, incoming) -> bool:
    pose_ok = outgoing.end_pose == incoming.start_pose
    support_ok = outgoing.end_support == incoming.start_support or "both" in {outgoing.end_support, incoming.start_support}
    orientation_ok = outgoing.end_orientation == incoming.start_orientation
    listing_ok = "*" in outgoing.compatible_with or incoming.id in outgoing.compatible_with
    return pose_ok and support_ok and orientation_ok and listing_ok


def sequence_compatible(moves) -> bool:
    return all(compatible(left, right) for left, right in zip(moves, moves[1:]))
