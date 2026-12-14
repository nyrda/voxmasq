#!/usr/bin/env bash
# Rents one VM, installs a configuration of this flake, runs a check on it, copies the
# results back and destroys the VM, without waiting on anyone in between (README.md).
# Usage: rent.sh LABEL OFFER SAMPLES_DIR [CONFIGURATION] [CHECK]
#   CONFIGURATION is nvidia (default) or nvidia-ab, CHECK check.sh (default) or check-ab.sh.
# Writes ~/.local/share/voxmasq-lab/LABEL-DATE: driver.log, create.json, stage0.log,
# install.log, results/ and status, DONE when every step passed and otherwise FAILED with
# the reason. Needs `vastai` with an API key and ~/.ssh/id_ed25519.pub. Build the
# configuration first, so no rented time goes to building.
set -u
label=${1:?label} offer=${2:?offer id} samples=$(realpath "${3:?samples folder}")
config=${4:-nvidia} check=${5:-check.sh}
here=$(dirname "$(realpath "$0")")
out=$HOME/.local/share/voxmasq-lab/$label-$(date +%F)
mkdir -p "$out"
exec >>"$out/driver.log" 2>&1
log() { echo "[$(date +%T)] $*"; }
ssh_options=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10
  -o ServerAliveInterval=15 -o LogLevel=ERROR)
vastai=$(command -v vastai)

log "create offer $offer"
vastai create instance "$offer" --image docker.io/vastai/kvm:ubuntu_cli_22.04-2025-11-21 \
  --disk 100 --ssh --direct --env '-p 741641:741641/udp' --cancel-unavail \
  --label "voxmasq-$label" --raw >"$out/create.json"
id=$(python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); print(d["new_contract"] if d.get("success") else "")' "$out/create.json")
if [ -z "$id" ]; then
  log "create failed"
  echo "FAILED create" >"$out/status"
  exit 1
fi
# A forgotten or hung run stops billing after 75 minutes.
systemd-run --user --unit="vast-destroy-$id" --on-active=75m /bin/sh -c "echo y | $vastai destroy instance $id"
destroy() {
  log "destroy $id"
  echo y | vastai destroy instance "$id"
  systemctl --user stop "vast-destroy-$id.timer" 2>/dev/null
}
trap destroy EXIT

address='' port=''
for _ in $(seq 120); do
  vastai show instance "$id" --raw >"$out/show.json" 2>/dev/null
  read -r state address port < <(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
p = (d.get("ports") or {}).get("22/tcp") or [{}]
print(d.get("actual_status"), (d.get("public_ipaddr") or "").strip() or "-", p[0].get("HostPort", "-"))' "$out/show.json")
  log "status $state $address:$port"
  if [ "$state" = running ] && [ "$port" != - ] && ssh "${ssh_options[@]}" -p "$port" root@"$address" true 2>/dev/null; then
    break
  fi
  case $state in exited | offline | failed)
    echo "FAILED instance $state" >"$out/status"
    exit 1
    ;;
  esac
  sleep 10
done
if ! ssh "${ssh_options[@]}" -p "$port" root@"$address" 'lspci -nnk | grep -A3 -i nvidia; nproc; free -g' >"$out/stage0.log" 2>&1; then
  log "no ssh"
  echo "FAILED no ssh" >"$out/status"
  exit 1
fi
log "ssh up $address:$port"

keys=$(mktemp -d) && chmod 755 "$keys"
install -Dm644 ~/.ssh/id_ed25519.pub "$keys/var/lib/voxmasq-lab/authorized_keys"
log "install start"
(cd "$here" && nix run github:nix-community/nixos-anywhere -- --flake ".#$config" --extra-files "$keys" \
  --ssh-port "$port" --post-kexec-ssh-port "$port" --ssh-option Compression=yes \
  --ssh-option StrictHostKeyChecking=no --ssh-option UserKnownHostsFile=/dev/null root@"$address") >"$out/install.log" 2>&1
installed=$?
rm -rf "$keys"
log "install exit $installed"
if [ "$installed" -ne 0 ]; then
  echo "FAILED install" >"$out/status"
  exit 1
fi

# The checks need the Hyprland session on the card.
for _ in $(seq 30); do
  ssh "${ssh_options[@]}" -p "$port" lab@"$address" 'pgrep -fi hyprland' >/dev/null 2>&1 && break
  sleep 10
done
log "lab up"
scp "${ssh_options[@]}" -P "$port" -r "$here/$check" "$here/nvml.py" "$samples" lab@"$address": >/dev/null
ssh "${ssh_options[@]}" -p "$port" lab@"$address" "setsid nohup bash $check ~/$(basename "$samples") >/dev/null 2>&1 &"
log "checks started"
for _ in $(seq 150); do
  sleep 20
  last=$(ssh "${ssh_options[@]}" -p "$port" lab@"$address" 'tail -n 1 ~/results/steps.log' 2>/dev/null)
  log "steps: $last"
  [ "$last" = "done" ] && break
done
scp "${ssh_options[@]}" -P "$port" -r lab@"$address":results "$out/" >/dev/null
log "fetched $(find "$out/results" -type f 2>/dev/null | wc -l) files"
steps=$out/results/steps.log
if [ ! -f "$steps" ]; then
  echo "FAILED checks did not start" >"$out/status"
elif [ "$(tail -n 1 "$steps")" != "done" ]; then
  echo "FAILED checks did not finish in time" >"$out/status"
elif grep -q '^fail ' "$steps"; then
  echo "FAILED $(grep '^fail ' "$steps" | cut -d' ' -f2 | tr '\n' ' ')" >"$out/status"
else
  echo DONE >"$out/status"
fi
log "$(cat "$out/status")"
