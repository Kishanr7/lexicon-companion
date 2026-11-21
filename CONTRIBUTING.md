# Contributing

Thanks for helping. A few things keep this project coherent:

- **Every feature works on the user's own words and the sentences where they met them.**
  Read the product rules in [CLAUDE.md](CLAUDE.md) before proposing a feature.
- **Free mode must keep working without AI or paid services**, and no data may leave
  the user's machine except what a feature clearly needs (see the README's privacy
  section).
- Record significant technical choices in [docs/decisions.md](docs/decisions.md).

## Setup

```sh
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[test]"
python -m playwright install chromium webkit firefox
pytest              # everything; add -m "not e2e" for the fast tests only
lexicon-companion   # run the app at http://localhost:8000
```

## Changes

- One logical change per commit, using [Conventional Commits](https://www.conventionalcommits.org/)
  (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`, `build:`, `ci:`), with a
  body explaining *why* when it isn't obvious.
- Every bug fix comes with a test that fails without it.
- Every commit leaves the app runnable and the tests passing.
- Open a pull request against `main`; CI must be green.
