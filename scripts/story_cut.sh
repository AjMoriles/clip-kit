#!/bin/sh
# story_cut.sh IN OUT START DUR "TOP TEXT"  -> 1080x1920 story teaser, Bangers banner at top, audio eased out
IN="$1"; OUT="$2"; SS="$3"; D="$4"; TXT="$5"
FO=$(python3 -c "print(max(0,$D-0.4))")
ffmpeg -y -v error -ss "$SS" -t "$D" -i "$IN" -vf "scale=1080:1920,drawtext=fontfile=brand/fonts/Bangers-Regular.ttf:text='$TXT':fontsize=96:fontcolor=white:borderw=7:bordercolor=black:x=(w-text_w)/2:y=230" \
  -af "afade=t=out:st=$FO:d=0.4" -c:v libx264 -crf 20 -preset veryfast -c:a aac -b:a 128k -movflags +faststart "$OUT"
