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

# Marca da produção: logótipo discreto + faixa animada no início e no fim
HERE=$(cd "$(dirname "$0")" && pwd)
BRAND_DIR=$(mktemp -d)
read -r W H < <(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0 "$IN" | tr ',' ' ')
python3 "$HERE/brand.py" "$HERE/logo.png" "$W" "$H" "$BRAND_DIR"
read -r WM_X WM_Y BN_Y SLIDE < "$BRAND_DIR/pos.txt"
END=$(python3 -c "print(round(max(0, $TOTAL - 4.5), 3))")

INPUTS=(-i "$IN")
MUSIC=""
N=1
if [ -n "$BGM" ] && [ -f "$BGM" ]; then
  echo "Música: $BGM"
  INPUTS+=(-stream_loop -1 -i "$BGM")
  MUSIC=1
  N=2
else
  echo "Sem música: só voz"
fi
INPUTS+=(-loop 1 -framerate 30 -i "$BRAND_DIR/wm.png" -loop 1 -framerate 30 -i "$BRAND_DIR/banner.png")

# faixa: 1 s a 6 s e nos últimos 4,5 s; o logótipo pequeno aparece entre as duas
FILTER="[0:v]${VIDEO_CHAIN}[base];\
[${N}:v]format=rgba[wm];\
[$((N+1)):v]format=rgba,split[b1][b2];\
[b1]fade=t=in:st=1:d=0.6:alpha=1,fade=t=out:st=5.4:d=0.6:alpha=1[intro];\
[b2]fade=t=in:st=${END}:d=0.8:alpha=1[outro];\
[base][wm]overlay=${WM_X}:${WM_Y}:enable='not(between(t,1,6))*lt(t,${END})'[v1];\
[v1][intro]overlay=(W-w)/2:'${BN_Y}+${SLIDE}*(1-min(1,max(0,(t-1)/0.6)))':enable='between(t,1,6)'[v2];\
[v2][outro]overlay=(W-w)/2:'${BN_Y}+${SLIDE}*(1-min(1,max(0,(t-${END})/0.8)))':enable='gte(t,${END})',format=yuv420p[v];"

if [ -n "$MUSIC" ]; then
  FILTER+="[0:a]${VOICE_CHAIN},asplit=2[vo][sc];\
[1:a]volume=0.23,afade=t=in:st=0:d=3,afade=t=out:st=${FADE_A}:d=3.5[bg];\
[bg][sc]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=600[duck];\
[vo][duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]"
else
  FILTER+="[0:a]${VOICE_CHAIN},alimiter=limit=0.95[a]"
fi

ffmpeg -y -hide_banner -loglevel error "${INPUTS[@]}" -filter_complex "$FILTER" \
  -map "[v]" -map "[a]" -t "$TOTAL" \
  -c:v libx264 -crf 19 -preset medium -r 30 -c:a aac -b:a 192k -movflags +faststart "$OUT"
rm -rf "$BRAND_DIR"
echo "OK: $OUT"
