import os
import shlex
from pathlib import Path

import tomlkit

from .locations import executable


def install_superkey():
    directory = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = directory / "keymasq/superkeys/voxmasq.toml"
    # Without an installed voxmasq, such as under `nix run`, Keymasq looks it up on PATH.
    command = shlex.quote(str(executable() or "voxmasq"))
    definition = tomlkit.dumps(
        {
            "name": "Voxmasq",
            "mode": "overload",
            "actions": {
                "overload_down": [{"action": "exec", "cmd": f"{command} start"}],
                "overload_up": [{"action": "exec", "cmd": f"{command} stop --wait"}],
            },
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x") as target:
            target.write(definition)
    except FileExistsError:
        return path, False
    return path, True
