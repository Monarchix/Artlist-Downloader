# Contributing

Bug reports, ideas and pull requests are welcome.

## Run the tests

You need [Node.js](https://nodejs.org) 20+ and [Python](https://www.python.org) 3.10+ on Windows.

```powershell
node tools/test-bridge-core.js
node tools/test-download-log.js
python tools/test_broker.py
python tools/test_e2e.py
```

The same tests run on every push (GitHub Actions).

## Ground rules

- **Keep it small and readable.** The userscript is one file on purpose, so people can read
  what they install.
- **Don't widen what the helper accepts** (origins, paths, file types) without a test that
  proves websites still can't use it.
- **No new `@connect` hosts or `@grant`s** unless the feature truly needs them; say why in the PR.
- **Bump `@version`** in the script header when you change behaviour, and add a line to
  the release notes.
- For security problems, use [private reporting](SECURITY.md), not a public issue.
