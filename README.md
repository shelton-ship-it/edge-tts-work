# Texto → Áudio / Vídeo (edge-tts + MoneyPrinterTurbo + Pixabay + Openverse)

Painel (Cloudflare Worker) → GitHub Actions → artifact (apagado após 1 dia).

## Estrutura do repo
- `.github/workflows/tts.yml`    só áudio (edge-tts)
- `.github/workflows/video.yml`  vídeo completo
- `scripts/fetch_media.py`       baixa vídeos reais do Pixabay; imagens só quando faltam vídeos
- `scripts/fetch_music.py`       busca música no Openverse, sem chave (CC0/domínio público; senão CC BY, ver credits.txt)
- `scripts/post.sh`              pós-produção ffmpeg (voz, música com sidechain, vinheta, fades)
- `bgm/`                         músicas .mp3 próprias (opcional; têm prioridade sobre o Openverse)

## Setup
1. GitHub > Settings > Secrets and variables > Actions > **New repository secret**:
   - `PIXABAY_API_KEY` (pixabay.com/api/docs)
2. Opcional: músicas tuas em `bgm/`.
3. Cloudflare: cola `worker.js` no editor (Deploy). Variáveis: `GH_OWNER`, `GH_REPO` (Text), `GH_TOKEN` (Secret).
4. O PAT precisa de Actions: Read and write.
