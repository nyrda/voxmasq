# nvidia-ab: the packages of `voxmasq-base` beside those under test, so check-ab.sh can run
# both on the same card in the same session (README.md, Before and after).
{ voxmasq-base, ... }:
let
  base = voxmasq-base.packages.x86_64-linux;
in
{
  environment.etc."voxmasq-lab/vulkan-base".source = base.default;
  environment.etc."voxmasq-lab/cuda-base".source = base.qwen-cuda;
}
