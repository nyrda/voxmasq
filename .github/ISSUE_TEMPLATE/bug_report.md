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
- Installation: AppImage, DEB, RPM, AUR (`voxmasq` or `voxmasq-bin`), Nix, or source
- For Nix: default, `#qwen-cuda`, or `#api` and whether you use NixOS or Home Manager
- Voxmasq version (`voxmasq --version`):
- Backend:
- GPU and driver (Vulkan, or CUDA with `#qwen-cuda`, for `qwen-local`):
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
