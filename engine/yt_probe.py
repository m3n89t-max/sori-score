"""유튜브 링크 채보(2-4) 사전 점검: Modal 서버 IP 에서 yt-dlp 로 소리만 받을 수 있는지 실측한다.

    modal run engine/yt_probe.py --url https://www.youtube.com/watch?v=jNQXAC9IVRw
"""
import json
import subprocess
import time

import modal

app = modal.App("sori-score-yt-probe")
image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg")
    .pip_install("yt-dlp")
)


@app.function(image=image, timeout=300)
def probe(url: str, client: str = "") -> dict:
    out = {"url": url, "client": client}
    base = ["yt-dlp", "--no-playlist", "--no-warnings"]
    if client:
        base += ["--extractor-args", f"youtube:player_client={client}"]
    t0 = time.time()
    try:
        meta = subprocess.run(base + ["--dump-json", "--skip-download", url], capture_output=True, text=True, timeout=120)
        if meta.returncode != 0:
            out["meta_error"] = meta.stderr.strip()[-600:]
            return out
        j = json.loads(meta.stdout)
        out.update(title=j.get("title"), duration=j.get("duration"), uploader=j.get("uploader"), meta_sec=round(time.time() - t0, 1))
        t1 = time.time()
        dl = subprocess.run(base + ["-f", "bestaudio/best", "-x", "--audio-format", "m4a", "--max-filesize", "60M",
                                    "-o", "/tmp/yt.%(ext)s", url], capture_output=True, text=True, timeout=240)
        if dl.returncode != 0:
            out["dl_error"] = dl.stderr.strip()[-600:]
            return out
        import os
        files = [(f, os.path.getsize(f"/tmp/{f}")) for f in os.listdir("/tmp") if f.startswith("yt.")]
        out.update(files=files, dl_sec=round(time.time() - t1, 1))
    except Exception as e:  # noqa: BLE001
        out["error"] = repr(e)[:600]
    return out


@app.local_entrypoint()
def main(url: str = "https://www.youtube.com/watch?v=jNQXAC9IVRw"):
    for client in ["", "android", "ios", "tv"]:
        print(json.dumps(probe.remote(url, client), ensure_ascii=False))
