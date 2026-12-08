#!/bin/sh
# Build demo/demo.mp4 (about 95 seconds) from demo/shots/*.png + title/end cards.
# Captions are short on-screen lines; no audio (screen-share style demo).
set -e
cd "$(dirname "$0")"
FONT=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
FONTB=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
OUT=demo.mp4
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

caption() { # $1 = textfile content, $2 = seconds, $3 = image, $4 = out
  printf '%s' "$1" > "$TMP/cap.txt"
  ffmpeg -y -v error -loop 1 -i "$3" -vf \
    "scale=1280:860:force_original_aspect_ratio=decrease,pad=1280:860:(ow-iw)/2:(oh-ih)/2,setsar=1,drawtext=textfile=$TMP/cap.txt:fontfile=$FONT:fontsize=24:fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=14:x=(w-text_w)/2:y=h-64" \
    -t "$2" -r 30 -pix_fmt yuv420p -c:v libx264 "$4"
}

card() { # $1 = title, $2 = subtitle, $3 = seconds, $4 = out
  printf '%s' "$1" > "$TMP/t.txt"
  printf '%s' "$2" > "$TMP/s.txt"
  ffmpeg -y -v error -f lavfi -i "color=c=0x0f172a:s=1280x860:d=$3" -vf \
    "drawtext=textfile=$TMP/t.txt:fontfile=$FONTB:fontsize=52:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2-30,drawtext=textfile=$TMP/s.txt:fontfile=$FONT:fontsize=24:fontcolor=#94a3b8:x=(w-text_w)/2:y=(h-text_h)/2+40" \
    -t "$3" -r 30 -pix_fmt yuv420p -c:v libx264 "$4"
}

card "PhishGraph" "See the campaign behind the email" 5 "$TMP/seg0.mp4"
caption "27 emails triaged: 13 phishing, 2 suspicious, 12 legitimate" 16 shots/inbox.png "$TMP/seg1.mp4"
caption "Every score is explained, point by point" 20 shots/email_m101.png "$TMP/seg2.mp4"
caption "Shared infrastructure exposes the campaign" 16 shots/campaigns.png "$TMP/seg3.mp4"
caption "The whole graph, live from the Relate store" 18 shots/graph.png "$TMP/seg4.mp4"
caption "Judges can query the graph directly with Cypher" 14 shots/cypher.png "$TMP/seg5.mp4"
card "PhishGraph" "Setup: pip install -r requirements.txt && python seed.py && python app.py" 6 "$TMP/seg6.mp4"

printf "file '%s/seg0.mp4'\nfile '%s/seg1.mp4'\nfile '%s/seg2.mp4'\nfile '%s/seg3.mp4'\nfile '%s/seg4.mp4'\nfile '%s/seg5.mp4'\nfile '%s/seg6.mp4'\n" "$TMP" "$TMP" "$TMP" "$TMP" "$TMP" "$TMP" "$TMP" > "$TMP/list.txt"
ffmpeg -y -v error -f concat -safe 0 -i "$TMP/list.txt" -c copy "$OUT"
ffprobe -v error -show_entries format=duration,size -of default=noprint_wrappers=1 "$OUT"
ls -la "$OUT"
