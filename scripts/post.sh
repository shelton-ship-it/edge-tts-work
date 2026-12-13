#!/usr/bin/env bash
# Uso: post.sh <video_mpt.mp4> [musica.mp3|""] <saida.mp4>
# Voz: loudnorm -16 LUFS, calor nos graves, menos agudos metálicos, reverb leve de igreja.
# Música (opcional): volume ~0,23, fade-in 3 s / fade-out 3,5 s, sidechain (baixa quando a voz fala).
# Imagem: vinheta, fade-in 0,5 s, fade para preto no fim, cauda de 3 s.
set -euo pipefail

IN="$1"; BGM="${2:-}"; OUT="$3"
TAIL=3

DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$IN")
TOTAL=$(python3 -c "print(round($DUR + $TAIL, 3))")
FADE_V=$(python3 -c "print(round($TOTAL - 2, 3))")
FADE_A=$(python3 -c "print(round($TOTAL - 3.5, 3))")

VOICE_CHAIN="loudnorm=I=-16:TP=-1.5:LRA=11,equalizer=f=180:t=q:w=1:g=2.5,equalizer=f=5000:t=q:w=1.5:g=-3,lowpass=f=9500,aecho=0.8:0.85:70|140:0.18|0.10,apad=pad_dur=${TAIL}"
VIDEO_CHAIN="tpad=stop_mode=clone:stop_duration=${TAIL},vignette=PI/5,fade=t=in:st=0:d=0.5,fade=t=out:st=${FADE_V}:d=2,format=yuv420p"

if [ -n "$BGM" ] && [ -f "$BGM" ]; then
  echo "Música: $BGM"
  ffmpeg -y -hide_banner -loglevel error \
    -i "$IN" -stream_loop -1 -i "$BGM" \
    -filter_complex "\
[0:v]${VIDEO_CHAIN}[v];\
[0:a]${VOICE_CHAIN},asplit=2[vo][sc];\
[1:a]volume=0.23,afade=t=in:st=0:d=3,afade=t=out:st=${FADE_A}:d=3.5[bg];\
[bg][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=600[duck];\
[vo][duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]" \
    -map "[v]" -map "[a]" -t "$TOTAL" \
    -c:v libx264 -crf 19 -preset medium -r 30 -c:a aac -b:a 192k -movflags +faststart "$OUT"
else
  echo "Sem música: só voz"
  ffmpeg -y -hide_banner -loglevel error \
    -i "$IN" \
    -filter_complex "[0:v]${VIDEO_CHAIN}[v];[0:a]${VOICE_CHAIN},alimiter=limit=0.95[a]" \
    -map "[v]" -map "[a]" -t "$TOTAL" \
    -c:v libx264 -crf 19 -preset medium -r 30 -c:a aac -b:a 192k -movflags +faststart "$OUT"
fi
echo "OK: $OUT"
