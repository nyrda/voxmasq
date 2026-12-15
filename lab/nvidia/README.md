# nvidia

A rented test machine for Voxmasq on NVIDIA: a KVM virtual machine with one whole card
passed through (VFIO), so the guest loads its own NVIDIA driver and the card behaves as in
a desktop without a monitor. NixOS from this flake, with Hyprland on the card's own KMS
device and a headless output `LAB-1`, the default (Vulkan) package installed, and the
`#qwen-cuda` package at `/etc/voxmasq-lab/cuda`. It holds no data: passwordless sudo, the
SSH keys given at install. The rental ends by destroying the machine.

## Before renting

Build everything here first, so no rented time goes to building:

    nix build .#nixosConfigurations.nvidia.config.system.build.toplevel

The install uploads what cache.nixos.org lacks, about 1.9 GB: the NVIDIA driver, the
CUDA libraries and the two workers. Generate the samples with `nix run .#tts` in the
model's own voice (an empty `XDG_DATA_HOME` and no `VOXMASQ_TTS_SPEAKER`), so no voice
of yours goes to the rented host, and add the public sample from `nix build .#sample`.

## The machine

Vast.ai, on-demand, `vms_enabled=true` (a VM, not a container), an RTX 20 series card
or newer (the open kernel module), 100 GB disk, Vast's VM template:

    vastai search offers 'vms_enabled=true rentable=true rented=false num_gpus=1 gpu_name=RTX_4060' --raw
    vastai create instance <offer> --image docker.io/vastai/kvm:ubuntu_cli_22.04-2025-11-21 \
      --disk 100 --ssh --direct --env '-p 741641:741641/udp' --cancel-unavail \
      --label voxmasq-nvidia --raw

Create one instance and check `"success": true` before trying another offer. Arm a
destroy timer at once, so a forgotten machine stops billing:

    systemd-run --user --on-active=150m /bin/sh -c 'echo y | vastai destroy instance <id>'

SSH goes to `public_ipaddr` on `.ports["22/tcp"][0].HostPort` from
`vastai show instance <id> --raw`, as root on Vast's image.

## Install

It wipes the VM's disk. From this directory:

    keys=$(mktemp -d) && chmod 755 "$keys"
    install -Dm644 ~/.ssh/id_ed25519.pub "$keys/var/lib/voxmasq-lab/authorized_keys"
    nix run github:nix-community/nixos-anywhere -- --flake .#nvidia \
      --extra-files "$keys" \
      --ssh-port <port> --post-kexec-ssh-port <port> \
      --ssh-option Compression=yes root@<address>

`--extra-files` puts your public key where sshd looks for it, so the repository holds
none. Its folder becomes the new system's `/`, so it must be mode 755, which `mktemp -d`
is not. Without `--post-kexec-ssh-port` the installer looks for the machine on port 22
after kexec. Afterwards the login is `lab@<address>`, and the session starts on tty1.
`nvidia-latest` and `nvidia-beta` install other driver branches.

## Checks

Copy `check.sh`, `nvml.py` and the samples over and start it detached, so a dropped
connection does not stop it:

    scp check.sh nvml.py lab@<address>: && scp -r samples lab@<address>:
    ssh lab@<address> 'setsid nohup bash check.sh ~/samples >/dev/null 2>&1 &'

It writes `~/results`: the card (`nvidia-smi`, `vulkaninfo`, the session's monitors),
`voxmasq doctor` for both packages, the model downloads, every sample through
`voxmasq demo` for 1.7B and 0.6B on the GPU with each package and 0.6B on the CPU, with
NVML sampling memory and load, a screenshot of the overlay on the session, and
the boot's warnings. `steps.log` ends with `done`. Copy `~/results` back, then destroy
the instance and check that `vastai show instances` is empty.

`nvml.py` reads the card's memory and load through `libnvidia-ml`, because the
`nvidia-smi` of nixpkgs' 595.104.02 driver segfaulted in the dynamic loader on the first
run. The driver itself worked.

## Before and after

To measure what a change does on NVIDIA, `nvidia-ab` installs the packages of
`voxmasq-base` beside those of this checkout, under `/etc/voxmasq-lab/vulkan-base` and
`cuda-base`, and `check-ab.sh` runs every sample through both builds of each package back
to back on the same card. Odd passes start with the base and even ones with the change, so
drift in the session hits both. `voxmasq-base` is `main` as locked in `flake.lock` and
follows this checkout's nixpkgs, so the two differ only in Voxmasq. To compare against
another commit, lock it before building, and restore `flake.lock` afterwards:

    nix flake lock --override-input voxmasq-base "git+file://$(realpath ../..)?rev=<commit>"
    nix build .#nixosConfigurations.nvidia-ab.config.system.build.toplevel

The install then uploads both builds' workers, which made it take 11 to 19 minutes.
`check-ab.sh` names its results `SETUP.{base,new}.SAMPLE.rPASS.{txt,err}` and skips the
overlay steps. `ab-report.py` prints for each setup the median and p90 wait after stop
before and after, the change in summed inference time, and the transcripts that differ:

    python3 ab-report.py ~/.local/share/voxmasq-lab/<label>-<date>/results

`rent.sh` does a whole rental without waiting on anyone, which keeps the rented time to the
install and the checks: it creates the instance, arms the destroy timer, waits for SSH,
installs, starts the check once the session is up, polls `steps.log`, copies the results
to `~/.local/share/voxmasq-lab/<label>-<date>` and destroys the instance, also when a step
fails. Several cards can run at once, each from its own `rent.sh`:

    ./rent.sh rtx5060ti <offer> samples nvidia-ab check-ab.sh &
    ./rent.sh rtx4060ti <offer> samples nvidia-ab check-ab.sh &

Follow `driver.log` in the output folder. `status` there ends a rental with `DONE` when
every step passed, or `FAILED` and the reason, such as the install, checks that did not
finish in time or the names of failed steps. Check `vastai show instances` is empty
afterwards. To find offers per card, search with each `gpu_name`, such as `RTX_5060_Ti`,
`RTX_4060_Ti` or `RTX_5070`, and sort by `dph_total`.

## Runs

2026-12-11, RTX 5060 Ti 16 GB (ASUS) in Manitoba at $0.135/h, driver 595.104.02 (open
module), 15 vCPUs, 24 GB RAM. An RTX 4060 offer failed first with "GPU error, unable to
start instance" and was destroyed. The install took 9 minutes and the checks 6, and both
rentals cost $0.05 in all. Both packages transcribed all five samples on the GPU, with
1.7B and 0.6B, and 0.6B on the CPU. The final text came 0.06 s (Vulkan 1.7B: 0.09 s) after
the audio ended, against 0.15 s on an RX 7900 XT, and 1.7B took 2.8 GiB (Vulkan) and
3.0 GiB (CUDA) of the card's memory. The overlay drew on the Hyprland session on the card,
and `voxmasq doctor` passed with both packages.

2026-12-14, the llama.cpp worker changes before and after with `rent.sh`, `nvidia-ab` and
`check-ab.sh`, on two cards rented at once: an RTX 5060 Ti 16 GB in Manitoba at $0.135/h
(15 vCPUs) and an RTX 4060 Ti 16 GB in Spain at $0.136/h (11 vCPUs), driver 595.104.02.
Each VM got the packages of `main` (27267bb) beside those of the change, and every sample
ran through both in turn, 1.7B twice with each package and 0.6B once. The installs took 19
and 11 minutes, the checks 12 and 14, and both rentals about $0.14 in all. All 70
transcripts matched between the two builds, both cards kept the original BF16 encoder
weights (`vulkaninfo` reports native BF16 and `NV_coopmat2`), and every setup finished
sooner after stop with the change. With 1.7B the median wait went from 0.066 to 0.057 s
(CUDA) and 0.091 to 0.079 s (Vulkan) on the RTX 5060 Ti, and from 0.130 to 0.112 s and
0.156 to 0.149 s on the RTX 4060 Ti, with 4 to 6% less GPU compute. The numbers are in
[docs/benchmarks.md](../../docs/benchmarks.md#local-hardware).
