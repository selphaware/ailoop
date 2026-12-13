# Releasing

Nothing here publishes on its own. Each step is run by hand.

## When the kit changes

1. Make the change in
   [ailoop-engineering](https://github.com/selphaware/ailoop-engineering),
   with its tests, and merge it.
2. Tag it there: `git tag v1.0.1 && git push origin v1.0.1`.
3. Here, move the submodule to the tag:

   ```bash
   git -C vendor/ailoop-engineering fetch --tags origin
   git -C vendor/ailoop-engineering checkout v1.0.1
   git -C vendor/ailoop-engineering rev-parse HEAD
   ```

4. Put that commit in `src/ailoop/_kitref.py` as `KIT_REF`, and the tag as
   `KIT_TAG`. The test suite fails if `KIT_REF` and the submodule disagree.
5. Commit the submodule move and `_kitref.py` together.

## Releasing ailoop

1. Bump `__version__` in `src/ailoop/__init__.py`.
2. Build from a clean checkout and check the result:

   ```bash
   git clone --recurse-submodules https://github.com/selphaware/ailoop /tmp/ailoop-release
   cd /tmp/ailoop-release
   python -m pip install build twine
   python -m build
   python -m twine check dist/*
   ```

3. Install the wheel into a clean venv, run both test suites
   (`tests/` and `vendor/ailoop-engineering/kit/tests/`).
4. Upload to TestPyPI first: `python -m twine upload --repository testpypi dist/*`.
5. On eagle1, in a new venv:
   `pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ ailoop`,
   then `ailoop init`, `ailoop key set`, `ailoop doctor --live` in a scratch
   project.
6. Upload to PyPI: `python -m twine upload dist/*`.
7. Tag this repo: `git tag v0.1.0 && git push origin v0.1.0`.
