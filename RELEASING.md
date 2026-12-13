# Releasing

Nothing publishes on its own. Publishing happens only when you run the
`release` workflow by hand.

## When the kit changes

1. Make the change in
   [ailoop-engineering](https://github.com/selphaware/ailoop-engineering),
   with its tests, and merge it with a merge commit (not squash), so the
   commit this package pins stays on `main`.
2. Tag it there: `git tag v2.0.1 <commit> && git push origin v2.0.1`.
3. Here, move the submodule to that commit:

   ```bash
   git -C vendor/ailoop-engineering fetch origin main --tags
   git -C vendor/ailoop-engineering checkout v2.0.1
   git -C vendor/ailoop-engineering rev-parse HEAD
   ```

4. Put that commit in `src/ailoop/_kitref.py` as `KIT_REF`, and the tag as
   `KIT_TAG`. The test suite fails if `KIT_REF` and the submodule disagree.
5. Commit the submodule move and `_kitref.py` together.

## One-time setup for PyPI (Trusted Publishing)

No API token is created or stored: PyPI trusts this repository's
`release.yml` workflow directly.

1. On [pypi.org](https://pypi.org/manage/account/publishing/), under
   "Publishing", add a **pending publisher**:
   - PyPI project name: `ailoop`
   - Owner: `selphaware`
   - Repository name: `ailoop`
   - Workflow name: `release.yml`
   - Environment name: `pypi`
2. Do the same on [test.pypi.org](https://test.pypi.org/manage/account/publishing/)
   with the environment name `testpypi` (a separate account).
3. In this repository's Settings > Environments, create `pypi` and
   `testpypi`. On `pypi`, add yourself as a required reviewer, so a real
   release always waits for your click.

## Releasing ailoop

1. Bump `__version__` in `src/ailoop/__init__.py`. A version can be
   uploaded once only; PyPI never accepts the same number twice.
2. Push, and wait for CI to pass on all six jobs.
3. Actions > release > Run workflow > `testpypi`. Then, in a new venv:

   ```bash
   pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ ailoop
   ```

   and run `ailoop init`, `ailoop key set` and `ailoop doctor --live` in a
   scratch project.
4. Actions > release > Run workflow > `pypi`.
5. Tag this repository: `git tag v0.1.0 && git push origin v0.1.0`.

Pre-release versions (`0.2.0rc1`) are only installed by `pip install --pre`,
so they are a safe way to try a release on PyPI itself.
