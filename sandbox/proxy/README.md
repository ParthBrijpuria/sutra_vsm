# sandbox/proxy/ — TODO (deferred from Stage 0a)

An egress-allowlist proxy (Squid or tinyproxy) for Docker agent containers: an internal-only Docker network, with `HTTPS_PROXY` pointing here, allowing only the engines' API hosts.

Stage 0a runs on the host (`LocalExecutor`), so there is no network isolation yet. See `docs/stage0_plan.md` change #6.
