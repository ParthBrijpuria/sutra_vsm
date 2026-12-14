# sandbox/claude-config/ — TODO (deferred from Stage 0a)

A clean Claude config folder, meant to be copied per run and pointed to with `CLAUDE_CONFIG_DIR` inside containers.

Stage 0a does **not** set `CLAUDE_CONFIG_DIR`, because that would hide the host's Claude Code login (plan change #3). It goes back in with the `DockerExecutor`.
