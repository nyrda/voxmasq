import os
import shlex
import shutil
from pathlib import Path

import tomlkit


def executable():
    return Path(shutil.which("voxmasq") or Path.home() / ".nix-profile/bin/voxmasq").absolute()


def install_superkey():
    directory = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = directory / "keymasq/superkeys/voxmasq.toml"
    command = shlex.quote(str(executable()))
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
