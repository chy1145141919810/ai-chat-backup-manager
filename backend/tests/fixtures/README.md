# Test fixtures

Everything in this folder is synthetic. The people, projects, paths and credentials were
made up for the tests. Never add real chat history here, not even in edited form.

- `mock_source/`: input for `MockAdapter`. `auth.json` and `.sandbox-secrets/` are decoys
  that the adapter must refuse to read.
- `codex/`, `claude_code/`, `antigravity/`: invented sessions in the layout of each
  application, including noise events and broken lines. Compressed files and databases are
  built from them while the tests run.
- `secrets.json`: strings for the redaction tests. Fake keys are split into parts so that
  secret scanners do not mistake them for real ones.
- `web_exports/`: invented conversations in the layout of the ChatGPT, Claude and Google
  Takeout exports. Archives, including damaged and malicious ones, are built by the tests.
