# Contributing

Bug reports, backend reports from other GPUs, and pull requests are welcome.
For larger changes, open an issue first so we can agree on the approach.

## Development

The checks run through Nix with flakes. They need no GPU, microphone, Keymasq
session, correction engine, or API key.

```sh
nix develop
nix flake check                  # Ruff and the pytest suite
nix build . .#api .#qwen-cuda  # packaging or native changes
scripts/check-arch.sh            # the build from source, in an Arch container
```

Run Python tools inside `nix develop` or with `nix develop -c`. Live inference
and desktop checks are described in [validation](docs/validation.md).

## Guidelines

- Match the surrounding code: small modules, async-friendly daemon operations,
  and comments that explain why rather than what.
- Update the docs and `examples/config.toml` when user-visible behavior
  changes, and add a line to `CHANGELOG.md`.
- New backends implement the interface in
  [architecture](docs/architecture.md#backend-interface) and get a section in
  [backends](docs/backends.md) with access, pricing, and privacy notes.
- Never commit API keys, audio, or transcripts of private speech.

[AGENTS.md](AGENTS.md) summarizes the code layout and work rules for coding
agents and people alike.

## Security

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md),
not in public issues.
