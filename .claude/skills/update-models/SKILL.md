---
name: update-models
description: Use when asked to update, add or refresh the Claude or Gemini models or effort levels in SessionDeck's Settings, or when a new model is released.
---

# Update the models in SessionDeck

The Settings page offers the models in two lists near the top of `session-deck.py`: `CLAUDE_MODELS` and `GEMINI_MODELS`. Bring them up to date from the sources below.

**Never fill in a model, ID or effort from memory.** If a source cannot be read, stop and say which one.

## Steps

1. **Claude models.** Read the "Model status" table at https://platform.claude.com/docs/en/about-claude/model-deprecations. Take the models marked Active. Leave out Mythos (restricted access).
2. **Claude efforts.** Read "Adjust effort level" at https://code.claude.com/docs/en/model-config: the levels of each model, and its default effort.
3. **Gemini models.** Run `agy models` (also look in `~/.local/bin`). If `agy` is not installed, use https://antigravity.google/docs/cli/reference and its links. The list depends on the account, so ask before removing a model that is only missing from `agy models`.
4. **Setting names.** Check that these still exist and accept the same values:
   - `model` and `modelSettings.<id>.effortLevel` at https://code.claude.com/docs/en/settings-reference
   - `model` at https://antigravity.google/schemas/v1/settings.json
   If they changed, `save_setting` and `all_settings` need a change too: explain it before making it.
5. **Edit the two lists**, then run the tests:
   ```bash
   python3 tests/unit.py
   SESSION_DECK_PORT=7339 python3 tests/smoke.py
   ```
   A test that names a model you removed needs a current model instead.
6. **Report** what was added, removed and changed, with the source of each. Do not commit, tag or change `VERSION` unless asked.

## The lists

`CLAUDE_MODELS`: `(ID, name, default effort, efforts, current)`

| Field | Meaning |
|---|---|
| ID | exactly as in the model status table |
| name | what people see, without "Claude" |
| default effort | what Claude Code uses when none is set; `""` if the model has no effort setting |
| efforts | `EFFORTS`, or fewer: `EFFORTS[:3]` without `xhigh`, `()` for none. Never `max`: the settings file does not accept it |
| current | `True` for the newest model of each family, shown first. `False` puts it under "Older models" |

Order: current models first, then older ones. Remove deprecated and retired models. People who have one saved still see it, under its ID.

`GEMINI_MODELS`: `(name, efforts)`. `agy models` prints `Gemini Helium (Medium)`: name, then effort. Write efforts exactly as printed (`Low`, `Medium`, `High`, `XHigh`). For `Orchestrator (Neon)` the brackets are part of the name and the efforts are `()`. A new effort word must also be added to the pattern in `geminiSettings` and to `test_lists_are_well_formed`.

## Where everything is

Rules and data formats are in `AGENTS.md`. In `session-deck.py`:

| Feature | Python | Page (`PAGE`) | Tests in `tests/unit.py` |
|---|---|---|---|
| Is a tool installed | `find_program`, `shell_lookup`, `installed` | `pick`, `draw` | `Programs` |
| Claude sessions | `sessions`, `delete_session`, `resume_session`, `new_session` | `drawSessions`, `card`, `row` | `tests/smoke.py` |
| Gemini sessions | `gemini_sessions`, `delete_gemini`, `resume_gemini`, `new_gemini` | same | `Gemini`, `GeminiActions` |
| Settings | `all_settings`, `save_setting`, `change_settings` | `drawSettings`, `claudeSettings`, `geminiSettings`, `cleanup` | `Settings` |
| Plugins | `plugins`, `gemini_plugins`, `turn_gemini_plugin` | `pluginList` | `Settings`, `GeminiPlugins` |
| Requests | `Handler`, `ACTIONS` | `send`, `refresh` | `tests/smoke.py` |
