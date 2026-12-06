"""Semantic transition checks using fields present in canonical moves.json."""


def compatible(outgoing, incoming) -> bool:
    # The shared library specifies neutral start/end pose semantics only.
    return outgoing.end_pose == incoming.start_pose


def sequence_compatible(moves) -> bool:
    return all(compatible(left, right) for left, right in zip(moves, moves[1:]))
