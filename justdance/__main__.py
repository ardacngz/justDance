"""Dispatch the choreography CLI and the character stage."""
import sys


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "character":
        from justdance.character.__main__ import main as character_main
        return character_main(args[1:])
    from justdance.cli import main as choreography_main
    return choreography_main(args)


if __name__ == "__main__":
    result = main()
    if isinstance(result, int):
        raise SystemExit(result)
