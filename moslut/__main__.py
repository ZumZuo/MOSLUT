"""This lets `python -m moslut` run the moslut command."""

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())
