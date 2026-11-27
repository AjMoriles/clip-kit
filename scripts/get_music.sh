#!/usr/bin/env bash
# Download the background-music library (Kevin MacLeod, incompetech.com, CC BY 4.0) listed in assets/music/popular/list.tsv.
# Every post that uses one must credit it: "🎵 <track> by Kevin MacLeod (incompetech.com) CC BY 4.0" (add_music.py prints the line).
set -u; cd "$(dirname "$0")/../assets/music/popular"
while IFS=$'\t' read -r name mood; do
  [ -z "$name" ] && continue; [ -f "$name.mp3" ] && continue
  enc=$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1]))" "$name")
  curl -fsSL -o "$name.mp3" "https://incompetech.com/music/royalty-free/mp3-royaltyfree/$enc.mp3" && echo "ok  $name" || { echo "skip $name"; rm -f "$name.mp3"; }
done < list.tsv
