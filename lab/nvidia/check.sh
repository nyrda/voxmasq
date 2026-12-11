#!/usr/bin/env bash
# Runs on the VM as lab: qualifies the default (Vulkan) and the CUDA package on the card.
# Usage: check.sh SAMPLES_DIR. Writes ~/results, one log per step and steps.log, and skips
# steps that passed, so it can run again after a dropped connection. Start it detached:
#   setsid nohup bash check.sh ~/samples >/dev/null 2>&1 &
set -u
samples=$(realpath "${1:?samples folder}")
R=~/results
mkdir -p "$R"

step() {
  local name=$1
  shift
  grep -qx "pass $name" "$R/steps.log" 2>/dev/null && return 0
  echo "start $name $(date +%T)" >>"$R/steps.log"
  if "$@" >"$R/$name.log" 2>&1; then
    echo "pass $name" >>"$R/steps.log"
  else
    echo "fail $name $?" >>"$R/steps.log"
  fi
}

# The session's variables, for the overlay and grim.
session_env() {
  local line
  while read -r line; do
    case $line in
    WAYLAND_DISPLAY=* | HYPRLAND_INSTANCE_SIGNATURE=* | XDG_RUNTIME_DIR=* | DBUS_SESSION_BUS_ADDRESS=*)
      export "${line?}"
      ;;
    esac
  done < <(systemctl --user show-environment)
}

# One isolated configuration per package and setup: stdout output, no correction.
configure() { # NAME MODEL DEVICE
  local dir=~/lab/$1
  mkdir -p "$dir/voxmasq"
  cat >"$dir/voxmasq/config.toml" <<EOF
backend = "qwen-local"
output = "stdout"

[backends.qwen-local]
model = "$2"
device = "$3"

[correction]
enabled = false
EOF
  echo "$dir"
}

card() {
  uname -r
  sudo cat /sys/module/nvidia_drm/parameters/modeset
  ls -l /dev/dri
  nvidia-smi || echo "nvidia-smi failed: $?"
  python3 ~/nvml.py
  vulkaninfo --summary
  session_env
  hyprctl monitors
}

doctor() { # PACKAGE
  XDG_CONFIG_HOME=$(configure "doctor-$1" auto auto) "/etc/voxmasq-lab/$1/bin/voxmasq" doctor
}

models() {
  voxmasq model download 1.7b && voxmasq model download 0.6b && voxmasq model list
}

# Every sample through `voxmasq demo`, at speaking pace, with the overlay on the session,
# while NVML samples memory and load.
run() { # PACKAGE MODEL DEVICE
  local name=$1-$2-$3 config wav
  config=$(configure "$name" "$2" "$3")
  session_env
  python3 ~/nvml.py 200 >"$R/$name.nvml" &
  local smi=$! failed=0 status
  for wav in "$samples"/*.wav; do
    echo "== $(basename "$wav" .wav)"
    XDG_CONFIG_HOME=$config /usr/bin/env time -v "/etc/voxmasq-lab/$1/bin/voxmasq" demo --sample "$wav" \
      >"$R/$name.$(basename "$wav" .wav).txt" 2>"$R/$name.$(basename "$wav" .wav).err"
    status=$?
    echo "exit $status"
    [ "$status" -eq 0 ] || failed=$((failed + 1))
    cat "$R/$name.$(basename "$wav" .wav).txt"
  done
  kill "$smi"
  # The step fails when any sample did, so steps.log shows it.
  [ "$failed" -eq 0 ]
}

# The overlay on the card's session: a screenshot while a sample plays.
overlay() { # PACKAGE
  local config
  config=$(configure "overlay-$1" 1.7b gpu)
  session_env
  XDG_CONFIG_HOME=$config "/etc/voxmasq-lab/$1/bin/voxmasq" demo --sample "$samples/jfk.wav" 2>"$R/overlay-$1.err" &
  local demo=$!
  sleep 7
  grim "$R/overlay-$1.png"
  hyprctl layers
  wait "$demo"
}

step card card
step models models
step doctor-vulkan doctor vulkan
step doctor-cuda doctor cuda
step run-vulkan-1.7b-gpu run vulkan 1.7b gpu
step run-vulkan-0.6b-gpu run vulkan 0.6b gpu
step run-cuda-1.7b-gpu run cuda 1.7b gpu
step run-cuda-0.6b-gpu run cuda 0.6b gpu
step run-vulkan-0.6b-cpu run vulkan 0.6b cpu
step overlay-vulkan overlay vulkan
step overlay-cuda overlay cuda
step journal journalctl -b -p warning --no-pager
echo "done" >>"$R/steps.log"
