# Prefixed by nix/tts.nix, which sets $model and the Vulkan drivers.

usage() {
  cat <<'EOF'
Usage: voxmasq-tts [options] [TEXT...]

Speaks TEXT, or standard input, with Qwen3-TTS 1.7B and writes mono 16-bit
WAV for `voxmasq demo --sample`.

  -o, --output FILE   output path (default: speech.wav)
  --rate HZ           sample rate (default: 16000, 24000 for Muse)
  --speaker FILE      recording whose voice to clone, wav or mp3
  --lang CODE         en, de, fr, es, it, pt, ru, zh, ja, or ko (default: en)
  --seed N            sampling seed (default: 1). The same seed, text, and
                      speaker repeat the same speech on the same device,
                      though not bit for bit.
  -h, --help          show this help

Without --speaker, the voice comes from VOXMASQ_TTS_SPEAKER, else from the
first existing file of $XDG_DATA_HOME/voxmasq/tts-speaker-LANG.wav and
$XDG_DATA_HOME/voxmasq/tts-speaker.wav, else the model's own.
EOF
}

die() {
  echo "voxmasq-tts: $*" >&2
  exit 2
}

output=speech.wav
rate=16000
speaker=${VOXMASQ_TTS_SPEAKER:-}
lang=en
seed=1
words=()
while (($#)); do
  case $1 in
    -o | --output | --rate | --speaker | --lang | --seed)
      if (($# < 2)) || [[ $2 == -o || $2 == -h || $2 == --* ]]; then
        die "$1 needs a value"
      fi
      case $1 in
        -o | --output) output=$2 ;;
        --rate) rate=$2 ;;
        --speaker) speaker=$2 ;;
        --lang) lang=$2 ;;
        --seed) seed=$2 ;;
      esac
      shift 2
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    --)
      shift
      words+=("$@")
      break
      ;;
    -*) die "unknown option $1, see --help" ;;
    *)
      words+=("$1")
      shift
      ;;
  esac
done

if ((${#words[@]})); then
  text=${words[*]}
else
  text=$(cat)
fi
[[ -n ${text//[[:space:]]/} ]] || die "no text to speak"

speakers=${XDG_DATA_HOME:-$HOME/.local/share}/voxmasq
for default_speaker in "$speakers/tts-speaker-$lang.wav" "$speakers/tts-speaker.wav"; do
  if [[ -z $speaker && -f $default_speaker ]]; then
    speaker=$default_speaker
  fi
done
[[ -z $speaker || -r $speaker ]] || die "cannot read speaker file $speaker"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# The model's 32K context needs about 6 GB of VRAM, 8K needs 3 GB. Each frame
# is 80 ms, so 6000 frames allow 8 minutes of speech, and llama-tts stops at
# 512 frames without -n.
frames=6000
args=(
  -m "$model/Qwen3-TTS-12Hz-1.7B-Base-Q8_0.gguf"
  -mm "$model/mmproj-Qwen3-TTS-12Hz-1.7B-Base-Q8_0.gguf"
  -ngl 99
  -c 8192
  -n "$frames"
  --seed "$seed"
  --tts-lang "$lang"
  -p "$text"
  -o "$work/speech.wav"
)
[[ -z $speaker ]] || args+=(--tts-speaker-file "$speaker")

# llama.cpp logs every tensor, so its log is shown only on failure.
if ! llama-tts "${args[@]}" >"$work/log" 2>&1; then
  cat "$work/log" >&2
  echo "voxmasq-tts: llama-tts failed" >&2
  exit 1
fi
if grep -q "generated $frames frames" "$work/log"; then
  echo "voxmasq-tts: the text needs more than 8 minutes of speech, split it" >&2
  exit 1
fi
sox "$work/speech.wav" -r "$rate" -c 1 -b 16 -e signed-integer -t wav "$output"
echo "$output: $(sox --i -D "$output") s${speaker:+, voice from $speaker}" >&2
