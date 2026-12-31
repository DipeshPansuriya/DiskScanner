# Contributing

Issues and pull requests are welcome. For a larger change, open an issue first.

## You need
macOS and Python 3.11 or newer. No runtime dependencies.

## Build and check
```sh
python3 -B -m unittest
python3 -m pip install -r .github/requirements-ci.txt
ruff check .
ruff format --check .
```
Any change to what may be moved to the Trash needs a test in `tests/test_trash.py`.

## Pull requests
- Keep one change per pull request and describe how you checked it.
- Do not commit secrets, `.env` files, personal data or machine-specific paths.
- Report security problems as described in [SECURITY.md](SECURITY.md), not in a pull request.
- By contributing you agree that your work is released under the [MIT license](LICENSE).
- Follow the [code of conduct](CODE_OF_CONDUCT.md).
