# Test candidate workflow skills

[Development](../development.md) · [MCP tools](../mcp.md)

These are proposed test procedures, not a released installation or a support
claim. The current broad plugin skill and server instructions remain the fallback.
Use a synthetic server and temporary databases for every test. Do not connect a
candidate test to personal records or Garmin.

Build into a new empty directory from the checkout root:

```sh
uv run python scripts/build_skill_candidates.py --output /tmp/afterset-skill-candidates
```

The directory contains `afterset-review.zip`, `afterset-record.zip`,
`afterset-troubleshoot.zip`, and `plugin/`. Each ZIP contains one complete skill
and its references. The candidate plugin contains the three skills and plugin
manifests. Its default MCP configuration starts `afterset-mcp`; replace or remove
that connection in an isolated test copy before loading the plugin. Never load the
unmodified candidate plugin in a synthetic test. `manifest.json` marks the output
unverified. Record the source commit or tree, the SHA-256 of each ZIP, plugin
manifest version, server version, client version, model and mode with every result.
The candidate inherits the checked-out plugin version; that version alone does not
identify a candidate build or prove server compatibility.

The candidate server must expose `get_workflow_guide` and the corresponding
training tools. Verify tool inventory and connection identity before test turns.
Compare `get_workflow_guide` output with the matching skill and references using
`scripts/check-skill-wheel.py`; the guide is an MCP fallback, not a native skill.
A tool call does not prove native skill activation. Record installation, skill
activation, reference loading, connector selection and behavior separately.

## ChatGPT cloud skills

In a private test workspace, upload each ZIP through the host's Skills upload
flow. Record the installed names and build hashes; verify references and a fresh
chat's explicit and indirect activation using an isolated synthetic connector.
Test Work and ordinary Chat separately, and mobile separately if available. A
server deployment or connector refresh does not update an uploaded skill.

## Claude cloud skills

In a private test account, upload the three individual ZIPs using the supported
skill upload flow. Enable only the isolated synthetic connector for test chats.
Verify installed names, references, exact connector identity and behavior in each
client and mode being assessed. Claude chat and Claude Code results are separate.

## Codex local plugin

Use a disposable environment with a unique candidate plugin identity, an isolated
synthetic MCP server, and no installed broad Afterset skill in that environment.
Verify exact skill and server inventory and reference reads before scoring a
native-skill run. The existing Codex conversation evaluator is an MCP-only
baseline; it disables native skill discovery and does not prove skill activation.
Do not enable unrestricted file access merely to make the candidate load.

The optional native evaluator stages the candidates, disables other discovered
skills for its process, and verifies candidate reads, outside-read denial and a
clean command environment before model input. For example:

```sh
uv run python -m scripts.conversation_eval.codex_native --live --case diagnostics_return --model MODEL --timeout 90 --output /tmp/afterset-codex-native.json
```

This tests implicit selection. Add `--skill record` for a separate explicit-skill
input test. Attachment is not proof of loading: inspect successful candidate
entrypoint and reference read events separately. A failed preflight or missing
reference evidence remains unverified. The command may incur model costs.

## Claude Code local plugin

The restricted synthetic evaluator stages a separate candidate copy, removes its
production MCP configuration, and checks the candidate commands and synthetic
server inventory before any test turn:

```sh
uv run python -m scripts.conversation_eval.claude_native --live --case diagnostics_return --model sonnet --timeout 90 --output /tmp/afterset-claude-diagnostics.json
```

This opt-in command may incur model costs. It uses Claude Code authentication;
report authentication or isolation failures as unverified. The report separates
skill calls, reference reads, tool calls, deterministic checks and semantic review.

## Replacement and rollback

Before testing a replacement, retain the previous skill artifacts and record their
versions and hashes. Use an isolated test workspace or profile so the broad skill
and candidate skills are not active together. Verify the new inventory and a
reference read, then exercise the workflow and the MCP guide fallback. If a test
fails, remove the candidates and restore the prior broad skill and connection;
verify the restored inventory and a normal workflow. Do not delete a working
installation or publish a replacement as part of a candidate test. Cloud skill
replacement, local plugin update and server deployment are separate operations.
