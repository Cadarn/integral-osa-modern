# Contributing

## Report a problem

Open an [issue](https://github.com/Cadarn/integral-osa-modern/issues). Please include:

- the command you ran and the end of its log
- the science window list
- your processor and operating system
- the image ID (`docker image inspect <image> --format '{{.Id}}'`)
- the calibration alias and catalogue version

If the same problem occurs in ISDC's own OSA image, it belongs to OSA rather than this project. Tell us anyway if you
are not sure.

## Change the code

```bash
uv sync --extra dev --group docs
uv run ruff check .
uv run pyright src
uv run pytest
uv run mkdocs build --strict
```

All four checks must pass. If you change a command or its help text, also run
`uv run python scripts/generate_command_reference.py`.

## Change the OSA build

Every change to the OSA source, the compiler settings or the calibration index must be described in
`docs/differences_from_osa.md`: what it changes, why, whether it can affect science output, how you tested it and how to
undo it. Read the original source before you write the reason.

Do not add OSA source code, OSA binaries or calibration files to this repository.

By contributing, you agree to license your contribution under the MIT licence.
