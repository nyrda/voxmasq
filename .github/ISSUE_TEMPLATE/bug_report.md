---
name: Bug report
about: Report a reproducible bug in Voxmasq
labels: bug
---

## Summary

Describe the bug clearly.

## Environment

- Distro:
- Desktop/compositor:
- Package: default (Qwen) / `#qwen-cuda` / `#voxtral` / `#api`, or NixOS / Home Manager module
- Voxmasq version (`voxmasq --version`):
- Backend:
- GPU and driver (ROCm or CUDA for `qwen-local`, Vulkan for `voxtral-local`):
- Microphone:
- Keymasq version (for pasting or typing issues):
- Correction engine and model, if enabled:

## Steps To Reproduce

1.
2.
3.

## Expected Behavior

What should have happened.

## Actual Behavior

What happened instead.

## Doctor Report

Paste the full output of `voxmasq doctor`, including the JSON report.

```json
{
}
```

## Logs

Include relevant excerpts from `journalctl --user -u voxmasq.service`.
Do not paste API keys, audio, or transcripts; logs should not contain them.

## Additional Context

Include backend settings, microphone details, or other context if useful.
