# Migrating from the experimental checkout

The maintained executable is now `voxmasq`. Backend names are `voxtral-local` and
`voxtral-api`. Old NeMo and VibeVoice commands and packages have been removed.

Run `voxmasq setup` to create `~/.config/voxmasq/config.toml`. The app deliberately
does not read or rewrite the old `~/.config/keymasq-voice` configuration or any
Keymasq profile. Select your microphone and backend explicitly.

To reuse an existing private Mistral key file without copying its contents:

```sh
voxmasq backend configure voxtral-api --set api_key_file ~/.config/keymasq-voice/mistral-api-key
voxmasq backend set voxtral-api
```

The file must be private, normally mode `600`. Existing `MISTRAL_API_KEY`
environment credentials also work. New interactive key entry writes under
`~/.config/voxmasq/credentials/`.

| Old setting or command | Replacement |
| --- | --- |
| `backend = "mistral"` | `backend = "voxtral-api"` |
| Standalone local Voxtral demo | `voxmasq demo --backend voxtral-local` |
| `mistral_key_file` | `[backends.voxtral-api] api_key_file` |
| `microphone` | `microphone`, unchanged node-name format |
| Top-level `ordered`, `down_ms`, `pause_ms`, `session_socket` | Same names under `[keymasq]` |
| `keymasq-voice run` | `voxmasq daemon` or `voxmasq.service` |
| `keymasq-voice start/stop/toggle/cancel` | Corresponding `voxmasq` commands |
| Generated profile/setup wizard | User bindings in Keymasq; `voxmasq setup` only configures Voxmasq |

NeMo-specific model/port/GPU/endpointing settings and transcript-stability/final
mode settings are removed. Both supported backends stream append-only text.
The local quant, API model and delay are pinned defaults, not a model picker.

If you enabled an old voice service, disable that old service yourself before
enabling Voxmasq, and update your chosen key bindings. The app does not stop or
modify other services during installation or setup.
