#!/usr/bin/env bash
# Reinstall the video-editing toolchain in a fresh cloud container.
# Usage: bash scripts/setup.sh   (run from the repo root)
set -euo pipefail
TOOLS="$HOME/tools"; mkdir -p "$TOOLS"

# FFmpeg
command -v ffmpeg >/dev/null || (apt-get update && apt-get install -y ffmpeg)

# yt-dlp (+ extras); YouTube extraction uses Node as its JS runtime
pip install -q -U "yt-dlp[default]" numpy pillow opencv-python-headless
mkdir -p "$TOOLS/models"
[ -f "$TOOLS/models/yunet.onnx" ] || curl -fL -o "$TOOLS/models/yunet.onnx" https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx

# Whisper (whisper.cpp) + base.en model
if [ ! -x "$TOOLS/whisper.cpp/build/bin/whisper-cli" ]; then
  git clone --depth 1 https://github.com/ggml-org/whisper.cpp "$TOOLS/whisper.cpp"
  cmake -S "$TOOLS/whisper.cpp" -B "$TOOLS/whisper.cpp/build" -DCMAKE_BUILD_TYPE=Release
  cmake --build "$TOOLS/whisper.cpp/build" -j"$(nproc)" --config Release
fi
M="$TOOLS/whisper.cpp/models/ggml-base.en.bin"
[ -f "$M" ] || curl -fL -o "$M" https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin
V="$TOOLS/whisper.cpp/models/ggml-silero-v6.2.0.bin"
[ -f "$V" ] || curl -fL -o "$V" https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v6.2.0.bin

# Remotion + HyperFrames (pinned in package.json)
npm install
echo "Toolchain ready."
bash "$(dirname "$0")/get_music.sh" || true
