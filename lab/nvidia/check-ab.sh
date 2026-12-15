#!/usr/bin/env bash
# Runs on an nvidia-ab VM as lab: the packages under test against those of `voxmasq-base`
# on the same card. Every sample goes through `voxmasq demo` with both builds back to back,
# base first on odd passes and second on even ones, so drift in the session hits both.
# Usage: check-ab.sh SAMPLES_DIR. Writes ~/results like check.sh, with result files named
# SETUP.{base,new}.SAMPLE.rPASS.{txt,err}, which ab-report.py reads. Start it detached:
#   setsid nohup bash check-ab.sh ~/samples >/dev/null 2>&1 &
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

configure() { # NAME MODEL DEVICE
  local dir=~/lab/$1
  mkdir -p "$dir/voxmasq"
  cat >"$dir/voxmasq/config.toml" <<CFG
backend = "qwen-local"
output = "stdout"

[backends.qwen-local]
model = "$2"
device = "$3"

[correction]
enabled = false
CFG
  echo "$dir"
}

card() {
  uname -r
  ls -l /dev/dri
  nvidia-smi || echo "nvidia-smi failed: $?"
  python3 ~/nvml.py
  vulkaninfo --summary
  nproc
  lscpu | grep -E 'Model name|Flags' | cut -c1-200
}

doctor() { # PACKAGE
  XDG_CONFIG_HOME=$(configure "doctor-$1" auto auto) "/etc/voxmasq-lab/$1/bin/voxmasq" doctor
}

models() {
  voxmasq model download 1.7b && voxmasq model download 0.6b && voxmasq model list
}

# Every sample with both builds of one package (vulkan or cuda), PASSES times, while NVML
# samples memory and load. The step fails when any run did, so steps.log shows it.
ab() { # PACKAGE MODEL DEVICE PASSES
  local name=$1-$2-$3 config wav s rep v pkg order failed=0
  config=$(configure "$name" "$2" "$3")
  session_env
  python3 ~/nvml.py 200 >"$R/$name.nvml" &
  local smi=$!
  for rep in $(seq "$4"); do
    if [ $((rep % 2)) -eq 1 ]; then order="base new"; else order="new base"; fi
    for wav in "$samples"/*.wav; do
      s=$(basename "$wav" .wav)
      for v in $order; do
        pkg=$1
        [ "$v" = base ] && pkg=$1-base
        echo "== $s $v r$rep"
        XDG_CONFIG_HOME=$config /usr/bin/env time -v "/etc/voxmasq-lab/$pkg/bin/voxmasq" demo --sample "$wav" \
          >"$R/$name.$v.$s.r$rep.txt" 2>"$R/$name.$v.$s.r$rep.err" || failed=$((failed + 1))
        cat "$R/$name.$v.$s.r$rep.txt"
      done
    done
  done
  kill "$smi"
  [ "$failed" -eq 0 ]
}

step card card
step models models
step doctor-vulkan doctor vulkan
step doctor-cuda doctor cuda
# 1.7B, the GPU default, twice: about 4 minutes per package for five samples of 31 s.
step ab-vulkan-1.7b-gpu ab vulkan 1.7b gpu 2
step ab-cuda-1.7b-gpu ab cuda 1.7b gpu 2
step ab-vulkan-0.6b-gpu ab vulkan 0.6b gpu 1
step ab-cuda-0.6b-gpu ab cuda 0.6b gpu 1
step ab-vulkan-0.6b-cpu ab vulkan 0.6b cpu 1
step journal journalctl -b -p warning --no-pager
echo "done" >>"$R/steps.log"
