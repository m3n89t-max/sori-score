"""반주 음원(MR) 멜로디·기타 채보 모델 학습 — Modal 앱 `sori-train-lead`.

노래방 반주는 미디 음원으로 만든 소리라, 멜로디 트랙이 표시된 공개 MIDI(Lakh MIDI Dataset, CC BY 4.0)를 여러 음색으로
연주시켜 '반주 + 멜로디' 소리와 정답 음표를 만들고, 기타 전용 모델(hf_midi_transcription)을 첫 가중치로 다듬는다.
자료·가중치는 Volume `sori-train`(/vol/lead)에만 두고 커밋하지 않는다. 채점 곡(sample/bench)은 학습에 쓰지 않는다.

  modal run engine/train_lead_app.py::download     # Lakh 받기 + 멜로디 트랙 있는 곡 고르기
"""
from __future__ import annotations

from pathlib import Path

import modal

LMD = ("http://hog.ee.columbia.edu/craffel/lmd/lmd_full.tar.gz", "https://hog.ee.columbia.edu/craffel/lmd/lmd_full.tar.gz")
HERE = Path(__file__).resolve().parent

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git", "curl", "libsndfile1", "fluidsynth", "fluid-soundfont-gm", "timgm6mb-soundfont")
    .pip_install("torch==2.5.1", "torchaudio==2.5.1", "numpy==1.26.4", "librosa==0.10.2", "soundfile", "pretty_midi", "mido",
                 "mir_eval", "scipy", "torchlibrosa", "matplotlib", "huggingface_hub<1", "setuptools<80", "h5py", "pandas")
    .run_commands("pip install --no-deps git+https://github.com/xavriley/hf_midi_transcription")
)
vol = modal.Volume.from_name("sori-train", create_if_missing=True)
app = modal.App("sori-train-lead")
ROOT = Path("/vol/lead")


@app.function(image=image, timeout=600)
def look(cmd: str):
    """이미지 안 확인용."""
    import subprocess
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    print(r.stdout, "\n[stderr]", r.stderr[-1500:])


@app.function(image=image, volumes={"/vol": vol}, cpu=2.0, memory=4096, timeout=2 * 3600, ephemeral_disk=600 * 1024)
def download():
    """Lakh 전체(1.6GB)를 Volume 에 한 파일로."""
    import subprocess
    ROOT.mkdir(parents=True, exist_ok=True)
    dst = ROOT / "lmd_full.tar.gz"
    for url in LMD if not dst.exists() else ():
        r = subprocess.run(["curl", "-sSL", "--fail", "-o", "/tmp/lmd.tgz", url], capture_output=True, text=True)
        print(url, r.returncode, r.stderr[-300:])
        if r.returncode == 0:
            subprocess.run(["cp", "/tmp/lmd.tgz", str(dst)], check=True)
            break
    print("size", dst.stat().st_size if dst.exists() else None)
    vol.commit()


# ---------- 자료 만들기 -------------------------------------------------------------------------------------------
SR = 16000
CLIP = 75.0                      # 곡마다 이만큼(초)만
SF2 = ("/usr/share/sounds/sf2/FluidR3_GM.sf2", "/usr/share/sounds/sf2/TimGM6mb.sf2")
# 노래방 반주에서 멜로디를 맡는 소리: 색소폰·오보에·클라리넷·플루트·팬플루트·휘파람·하모니카·아코디언·리드·목소리·바이올린·
# 트럼펫·비브라폰·기타·전자피아노·피아노
LEADS = [64, 65, 65, 66, 66, 67, 68, 69, 71, 73, 73, 74, 75, 78, 79, 22, 22, 21, 80, 81, 82, 85, 52, 53, 54, 40, 48, 56, 59, 61,
         11, 12, 24, 25, 26, 27, 28, 29, 30, 4, 5, 0, 1]
GUITARS = range(24, 32)


def _parse(item):
    """MIDI 바이트 → 쓸 만하면 (이름, 바이트, 멜로디 트랙 번호, 중복 판별 열쇠), 아니면 None."""
    import io
    import re
    import warnings

    import numpy as np
    import pretty_midi
    warnings.filterwarnings("ignore")
    name, data = item
    try:
        pm = pretty_midi.PrettyMIDI(io.BytesIO(data))
    except Exception:  # noqa: BLE001 — 깨진 파일이 많다
        return None
    if not 60 <= pm.get_end_time() <= 600 or len(pm.instruments) < 4:
        return None
    best = None
    for k, i in enumerate(pm.instruments):
        if i.is_drum or not re.search(r"melod|vocal|voice|voce|sing|canto|gesang|chant", i.name or "", re.I) \
                or re.search(r"back|harm|choir|chor|2nd|bgv|counter", i.name or "", re.I) or len(i.notes) < 60:
            continue
        ns = sorted(i.notes, key=lambda n: n.start)
        over = np.mean([b.start < a.end - 0.06 for a, b in zip(ns, ns[1:])])
        med = np.median([n.pitch for n in ns])
        if over < 0.08 and 52 <= med <= 88 and (best is None or len(ns) > best[1]):
            best = (k, len(ns), tuple(int(n.pitch) for n in ns[:24]))
    return (name, data, best[0], best[2]) if best else None


@app.function(image=image, volumes={"/vol": vol}, cpu=16.0, memory=32768, timeout=3 * 3600, ephemeral_disk=600 * 1024)
def scan(limit: int = 6000):
    """멜로디 트랙이 표시된 곡만 골라 묶음(pickle) 40개로."""
    import multiprocessing as mp
    import pickle
    import re
    import shutil
    import tarfile
    shutil.copy(ROOT / "lmd_full.tar.gz", "/tmp/lmd.tgz")
    want = re.compile(rb"melod|vocal|voice|voce|canto|gesang|chant", re.I)

    def cands():
        with tarfile.open("/tmp/lmd.tgz", "r|gz") as t:
            for m in t:
                if m.isfile() and 8000 < m.size < 400_000:
                    b = t.extractfile(m).read()
                    if want.search(b):
                        yield m.name, b
    seen, out = set(), []
    with mp.Pool(16) as pool:
        for n, r in enumerate(pool.imap_unordered(_parse, cands(), chunksize=16)):
            if r and r[3] not in seen:
                seen.add(r[3])
                out.append(r[:3])
            if n % 5000 == 0:
                print("본 것", n, "고른 것", len(out), flush=True)
            if len(out) >= limit:
                pool.terminate()
                break
    (ROOT / "midi").mkdir(exist_ok=True)
    for k in range(40):
        (ROOT / "midi" / f"{k:02d}.pkl").write_bytes(pickle.dumps(out[k::40]))
    vol.commit()
    print("곡", len(out))


def _synth(pm, sf2: str, tmp: Path, seconds: float):
    import subprocess

    import numpy as np
    import soundfile as sf
    from scipy.signal import resample_poly
    n = int(seconds * SR)
    if not any(i.notes for i in pm.instruments):
        return np.zeros(n, np.int16)
    pm.write(str(tmp / "a.mid"))
    subprocess.run(["fluidsynth", "-ni", "-q", "-g", "0.5", "-r", "32000", "-F", str(tmp / "a.wav"), sf2, str(tmp / "a.mid")],
                   check=True, capture_output=True, timeout=300)
    y, _ = sf.read(str(tmp / "a.wav"), dtype="float32", always_2d=True)
    y = resample_poly(y.mean(axis=1), 1, 2)[:n]
    y = np.pad(y, (0, n - len(y)))
    peak = np.abs(y).max()
    return (y / max(peak, 1e-4) * 0.9 * 32767).astype(np.int16) if peak > 1e-4 else np.zeros(n, np.int16)


@app.function(image=image, volumes={"/vol": vol}, cpu=2.0, memory=4096, timeout=2 * 3600, max_containers=40)
def render(k: int) -> tuple[int, int]:
    """묶음 k 의 곡들 → /vol/lead/songs/<k>_<i>.npz: 소리 stems(멜로디·기타·그 밖의 반주·베이스와 드럼) + 정답 음표."""
    import copy
    import io
    import pickle
    import random
    import tempfile
    import warnings

    import numpy as np
    import pretty_midi
    warnings.filterwarnings("ignore")
    rng = random.Random(k)
    out = ROOT / "songs"
    out.mkdir(exist_ok=True)
    ok = bad = 0
    for i, (name, data, lead) in enumerate(pickle.loads((ROOT / "midi" / f"{k:02d}.pkl").read_bytes())):
        dst = out / f"{k:02d}_{i:04d}.npz"
        if dst.exists():
            ok += 1
            continue
        try:
            pm = pretty_midi.PrettyMIDI(io.BytesIO(data))
            starts = np.array([n.start for n in pm.instruments[lead].notes])
            t0 = max(0.0, float(rng.choice(list(starts[: max(1, len(starts) // 2)]))) - rng.uniform(0.5, 6))
            groups = {"lead": [], "guitar": [], "other": [], "low": []}
            for j, ins in enumerate(pm.instruments):
                c = copy.deepcopy(ins)
                c.notes = [pretty_midi.Note(n.velocity, n.pitch, max(0.0, n.start - t0), min(CLIP, n.end - t0))
                           for n in ins.notes if n.end > t0 + 0.03 and n.start < t0 + CLIP - 0.05]
                c.pitch_bends = [pretty_midi.PitchBend(b.pitch, max(0.0, b.time - t0)) for b in ins.pitch_bends if b.time < t0 + CLIP]
                c.control_changes = [pretty_midi.ControlChange(x.number, x.value, max(0.0, x.time - t0))
                                     for x in ins.control_changes if x.time < t0 + CLIP and x.number in (1, 7, 10, 11, 64, 91)]
                if j == lead:
                    if rng.random() < 0.75:
                        c.program = rng.choice(LEADS)
                    c.is_drum = False
                    groups["lead"].append(c)
                elif ins.is_drum or 32 <= ins.program < 40:
                    groups["low"].append(c)
                elif ins.program in GUITARS:
                    groups["guitar"].append(c)
                else:
                    groups["other"].append(c)
            if len(groups["lead"][0].notes) < 15:
                bad += 1
                continue
            ys, notes = [], {}
            with tempfile.TemporaryDirectory() as td:
                for g in ("lead", "guitar", "other", "low"):
                    q = pretty_midi.PrettyMIDI()
                    q.instruments = groups[g]
                    ys.append(_synth(q, rng.choice(SF2), Path(td), CLIP))
                    notes[g] = np.array([[n.start, n.end, n.pitch, n.velocity] for x in groups[g] if not x.is_drum for n in x.notes],
                                        np.float32).reshape(-1, 4)
            if not ys[0].any():
                bad += 1
                continue
            np.savez(dst, y=np.stack(ys), lead=notes["lead"], guitar=notes["guitar"], other=notes["other"],
                     program=groups["lead"][0].program, name=name)
            ok += 1
        except Exception as e:  # noqa: BLE001
            bad += 1
            if bad < 4:
                print(k, i, repr(e)[:200], flush=True)
    vol.commit()
    print("묶음", k, "됨", ok, "버림", bad, flush=True)
    return ok, bad


@app.local_entrypoint()
def make(limit: int = 4000):
    scan.remote(limit)
    print("모두", [sum(x) for x in zip(*render.map(range(40)))])


# ---------- 이미 공개된 같은 구조 모델들을 그대로 써 보기 -------------------------------------------------------------
ZOO = ("guitar-gaps.pth", "guitar-fl.pth", "guitar-gaps-paper-version-12200_iterations.pth", "filosax_25k.pth", "piano.pth",
       "filobass_20000_iterations.pth")


@app.function(image=image.run_commands("pip install --no-deps git+https://github.com/xavriley/piano_transcription_inference"),
              volumes={"/vol": vol}, gpu="T4", cpu=4.0, memory=16384, timeout=1800)
def infer(ck: str, files: list) -> tuple[str, dict]:
    """가중치 하나로 여러 소리를: {파일: [[시작, 끝, 음, 세기], ...]}. ck: 공개 모델 파일 이름 또는 /vol/... 가중치.
    세기 0.1 이상인 시작을 모두 돌려준다 (문턱은 받는 쪽에서)."""
    import librosa
    import numpy as np
    import torch
    from huggingface_hub import hf_hub_download
    from piano_transcription_inference.models import Regress_onset_offset_frame_velocity_CRNN as Net
    def weights(name):
        sd = torch.load(name if name.startswith("/vol") else hf_hub_download("xavriley/midi-transcription-models", name),
                        map_location="cpu", weights_only=False)
        sd = sd.get("model", sd)
        return sd.get("note_model", sd)
    net = Net(frames_per_second=FPS, classes_num=88)
    first, *more = ck.split("@")                           # "가중치@다른 가중치@비율": 둘을 섞은 것 (비율 = 첫째 몫)
    sd = weights(first)
    if more:
        base, a = weights(more[0]), float(more[1])
        sd = {k: a * v + (1 - a) * base[k] if k in base and v.is_floating_point() else v for k, v in sd.items()}
    print(ck, net.load_state_dict(sd, strict=False), flush=True)
    net = net.cuda().eval()
    out, hop = {}, SEG / 2
    for f in files:
        y = librosa.load(f"/vol/{f}", sr=SR)[0]
        y = y / (np.abs(y).max() + 1e-9) * 0.7
        pad = int(SR * hop / 2)                                # 10초 조각을 5초씩 옮기며 가운데 5초만 쓴다
        count = int(np.ceil(len(y) / SR / hop))
        x = np.pad(y, (pad, int(SR * SEG) * 2))
        on, fr = [], []
        with torch.no_grad():
            for k in range(0, count, 8):
                b = np.stack([x[int(q * hop * SR): int(q * hop * SR) + int(SEG * SR)] for q in range(k, min(k + 8, count))])
                o = net(torch.from_numpy(b.astype(np.float32)).cuda())
                a, n = int(hop / 2 * FPS), int(hop * FPS)
                on += list(o["reg_onset_output"][:, a: a + n].cpu().numpy())
                fr += list(o["frame_output"][:, a: a + n].cpu().numpy())
        on, fr = np.concatenate(on), np.concatenate(fr)
        ps = peaks(on, fr, 0.1)
        nxt: dict = {}
        notes = []
        for t, p, c in reversed(ps):
            a = int(t * FPS) + 3
            b = min(len(fr), int(nxt.get(p, 1e9) * FPS) if p in nxt else len(fr), a + 1000)
            low = np.flatnonzero(fr[a:b, p - LOW] < 0.1)
            notes.append([round(t, 3), round((a + (int(low[0]) if len(low) else b - a)) / FPS, 3), p, round(c, 3)])
            nxt[p] = t
        out[f] = sorted(notes)
        print(ck, f, len(notes), flush=True)
    return ck, out


models = modal.Volume.from_name("sori-models", create_if_missing=True)


@app.function(image=image, volumes={"/vol": vol, "/models": models}, cpu=2.0, memory=8192, timeout=600)
def publish(kind: str, first: str, base: str = "", share: float = 1.0, note: str = ""):
    """고른 가중치를 엔진이 읽는 자리(/models/<kind>.pth, kind: lead|guitar)에. base 를 주면 share 만큼 섞는다."""
    import json
    import torch
    from huggingface_hub import hf_hub_download

    def weights(name):
        sd = torch.load(name if name.startswith("/vol") else hf_hub_download("xavriley/midi-transcription-models", name),
                        map_location="cpu", weights_only=False)
        sd = sd.get("model", sd)
        return sd.get("note_model", sd)
    sd = weights(first)
    if base:
        b = weights(base)
        sd = {k: share * v + (1 - share) * b[k] if k in b and v.is_floating_point() else v for k, v in sd.items()}
    out = Path("/models")
    torch.save({"model": {k: v.clone() for k, v in sd.items()}}, out / f"{kind}.tmp")
    (out / f"{kind}.tmp").replace(out / f"{kind}.pth")
    (out / f"{kind}.json").write_text(json.dumps({"first": first, "base": base, "share": share, "note": note}, ensure_ascii=False))
    models.commit()
    print(kind, len(sd), (out / f"{kind}.pth").stat().st_size >> 20, "MB", flush=True)


# ---------- 학습 ---------------------------------------------------------------------------------------------------
FPS, SEG = 100, 10.0             # hf_midi_transcription 과 같은 틀: 초당 100칸, 10초 조각, 음 88개
LOW = 21
train_image = image.run_commands("pip install --no-deps git+https://github.com/xavriley/piano_transcription_inference")


def _targets(notes, t0: float):
    """10초 조각의 정답: 시작·끝(±50ms 세모꼴), 울림, 세기 (칸, 88)."""
    import numpy as np
    n = int(SEG * FPS) + 1
    on, off, fr, vel, at = (np.zeros((n, 88), np.float32) for _ in range(5))
    tt = np.arange(n) / FPS
    for s, e, p, v in notes:
        s, e, k = s - t0, max(e, s + 0.03) - t0, int(p) - LOW
        if e <= 0 or s >= SEG or not 0 <= k < 88:
            continue
        for arr, x in ((on, s), (off, e)):
            a, b = max(0, int((x - 0.05) * FPS)), min(n, int((x + 0.05) * FPS) + 2)
            if a < b:
                arr[a:b, k] = np.maximum(arr[a:b, k], np.clip(1 - np.abs(tt[a:b] - x) / 0.05, 0, None))
        a, b = max(0, int(round(s * FPS))), min(n, int(round(e * FPS)) + 1)
        fr[a:b, k] = 1
        if 0 <= s and a < n:
            vel[a, k], at[a, k] = v / 128, 1
    return on, off, fr, vel, at


def _mix(y, rng, task: str):
    """stems(멜로디·기타·반주·저음)를 무작위 크기로 섞고, 음색·잡음을 흔든다. 멜로디가 안 들릴 만큼 작게는 하지 않는다."""
    import numpy as np
    rms = np.sqrt((y ** 2).mean(axis=1)) + 1e-6
    g = np.array([rng.uniform(-5, 7), rng.uniform(-9, 3), rng.uniform(-8, 3), rng.uniform(-10, 4)], np.float32)
    if task == "guitar":
        g = np.array([rng.uniform(-14, 0), rng.uniform(-2, 6), rng.uniform(-14, 0), rng.uniform(-14, 0)], np.float32)
    if task == "guitar" and rms[1] > 1e-3 and rng.random() < 0.45:     # 일그러진 전자기타: 앰프 + 스피커 통
        d = np.tanh(y[1] / rms[1] * 10 ** rng.uniform(0.0, 1.3) + rng.uniform(-0.2, 0.2))
        f = np.fft.rfft(d)
        hz = np.fft.rfftfreq(len(d), 1 / SR)
        f *= (hz / (hz + rng.uniform(60, 140))) / (1 + (hz / rng.uniform(3000, 6000)) ** 4)
        y = y.copy()
        y[1] = np.fft.irfft(f, len(d))
        rms[1] = y[1].std() + 1e-6
    live = rms > 1e-3
    w = np.where(live, 10 ** (g / 20) / rms, 0)
    if rng.random() < 0.35:                                   # 베이스·드럼을 뺀 입력도 배우게
        w[3] *= rng.choice([0, 0.1])
    if rng.random() < 0.15:
        w[1] = 0
    x = (w[:, None] * y).sum(axis=0)
    f = np.fft.rfft(x)                                        # 넓은 이퀄라이저 + 높은 소리 깎기(압축 음원)
    hz = np.fft.rfftfreq(len(x), 1 / SR)
    pts = np.array([0, 100, 250, 600, 1500, 3500, 8000])
    f *= 10 ** (np.interp(hz, pts, rng.uniform(-6, 6, len(pts))) / 20)
    if rng.random() < 0.3:
        f *= 1 / (1 + (hz / rng.uniform(3500, 7500)) ** 8)
    x = np.fft.irfft(f, len(x))
    if rng.random() < 0.4:                                    # 잔향: 지수로 줄어드는 잡음
        n = int(SR * rng.uniform(0.2, 0.9))
        ir = rng.standard_normal(n) * np.exp(-6 * np.arange(n) / n)
        m = len(x) + n
        wet = np.fft.irfft(np.fft.rfft(x, m) * np.fft.rfft(ir, m), m)[: len(x)]
        x = x + rng.uniform(0.05, 0.35) * wet * x.std() / (wet.std() + 1e-9)
    if rng.random() < 0.3:
        x = np.tanh(x / (x.std() + 1e-9) * rng.uniform(0.3, 0.9))
    x = x + rng.standard_normal(len(x)) * x.std() * 10 ** (rng.uniform(-60, -30) / 20)
    return (x / (np.abs(x).max() + 1e-9) * rng.uniform(0.2, 0.95)).astype(np.float32)


@app.function(image=train_image, volumes={"/vol": vol}, gpu="A10G", cpu=12.0, memory=49152, timeout=12 * 3600,
              ephemeral_disk=600 * 1024)
def train(name: str, task: str = "lead", init: str = "guitar-gaps.pth", steps: int = 20000, batch: int = 12, lr: float = 5e-4,
          every: int = 2000):
    """task lead: 멜로디만 / guitar: 기타만. 검증(합성 곡, 학습에 안 쓴 5%)에서 음표 F1 이 가장 좋은 가중치를 best.pth 로."""
    import io
    import json
    import shutil
    import time
    import zipfile

    import mir_eval
    import numpy as np
    import torch
    from concurrent.futures import ThreadPoolExecutor
    from huggingface_hub import hf_hub_download
    from piano_transcription_inference.models import Regress_onset_offset_frame_velocity_CRNN as Net

    ck = init if init.startswith("/vol") else hf_hub_download("xavriley/midi-transcription-models", init)
    sd = torch.load(ck, map_location="cpu", weights_only=False)
    sd = sd.get("model", sd)
    net = Net(frames_per_second=FPS, classes_num=88)
    print("가중치", net.load_state_dict(sd.get("note_model", sd), strict=False), flush=True)
    net = net.cuda()
    for m in (net.spectrogram_extractor, net.logmel_extractor):      # 소리 → 멜은 32비트로 (나머지는 16비트 혼합)
        def full(x, f=m.forward):
            with torch.autocast("cuda", enabled=False):
                return f(x.float())
        m.forward = full
    scaler = torch.amp.GradScaler("cuda")
    dropout = torch.nn.functional.dropout                            # 모델 코드의 inplace dropout 은 혼합 정밀도와 부딪친다
    torch.nn.functional.dropout = lambda x, p=0.5, training=True, inplace=False: dropout(x, p, training, False)
    sigmoid = torch.sigmoid                                          # 16비트에서는 확신한 틀린 음이 정확히 1 이 되어 고칠 신호가 사라진다(gtr1 이 무너진 까닭)

    def full_sigmoid(x):
        with torch.autocast("cuda", enabled=False):
            return sigmoid(x.float())
    torch.sigmoid = full_sigmoid
    with torch.autocast("cuda", dtype=torch.float16):                # 자료를 옮기기 전에 한 번 돌려 본다 (메모리·오류)
        o = net(torch.randn(batch, int(SEG * SR), device="cuda") * 0.1)
        assert all(v.dtype == torch.float32 for v in o.values()), {k: v.dtype for k, v in o.items()}
        t = sum(v.mean() for v in o.values())
    scaler.scale(t).backward()
    net.zero_grad(set_to_none=True)
    print("시험 통과, 메모리", round(torch.cuda.max_memory_allocated() / 2 ** 30, 1), "GB", flush=True)

    src = sorted((ROOT / "songs").glob("*.npz"))
    local = Path("/tmp/songs")
    local.mkdir(exist_ok=True)
    key = {"lead": "lead", "guitar": "guitar"}[task]

    def fetch(f):
        z = np.load(io.BytesIO(f.read_bytes()), allow_pickle=True)
        if len(z[key]) < 15:
            return None
        np.save(local / f"{f.stem}.npy", z["y"])
        return f.stem, z[key]
    with ThreadPoolExecutor(24) as ex:
        songs = [x for x in ex.map(fetch, src) if x]
    val = [s for i, s in enumerate(songs) if i % 20 == 0][:100]
    trn = [s for i, s in enumerate(songs) if i % 20]
    print("곡", len(songs), "학습", len(trn), "검증", len(val), flush=True)

    class Data(torch.utils.data.IterableDataset):
        def __iter__(self):
            info = torch.utils.data.get_worker_info()
            rng = np.random.default_rng((info.seed if info else 0) % 2 ** 32)
            while True:
                stem, notes = trn[rng.integers(len(trn))]
                y = np.load(local / f"{stem}.npy", mmap_mode="r")
                t0 = rng.uniform(0, CLIP - SEG)
                a = int(t0 * SR)
                x = _mix(np.asarray(y[:, a: a + int(SEG * SR)], np.float32) / 32767, rng, task)
                yield (x, *_targets(notes, a / SR))

    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, lr, total_steps=steps, pct_start=0.05)
    dl = iter(torch.utils.data.DataLoader(Data(), batch_size=batch, num_workers=12, pin_memory=True, prefetch_factor=4))
    bce = torch.nn.functional.binary_cross_entropy
    run = ROOT / "runs" / name
    run.mkdir(parents=True, exist_ok=True)

    vrng = np.random.default_rng(7)
    vset = []
    for stem, notes in val:
        y = np.load(local / f"{stem}.npy", mmap_mode="r")
        for t0 in (5.0, 30.0, 55.0):
            a = int(t0 * SR)
            vset.append((_mix(np.asarray(y[:, a: a + int(SEG * SR)], np.float32) / 32767, vrng, task),
                         [n for n in notes if t0 + 0.05 <= n[0] < t0 + SEG - 0.1], t0))

    ema = {k: v.detach().clone() for k, v in net.state_dict().items()}

    def check() -> dict:
        now = {k: v.detach().clone() for k, v in net.state_dict().items()}
        net.load_state_dict(ema)                                     # 검증과 저장은 가중치 평균으로
        s = _check()
        net.load_state_dict(now)
        return s

    def _check() -> dict:
        net.eval()
        score = {}
        with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16):
            outs = []
            for i in range(0, len(vset), batch):
                o = net(torch.from_numpy(np.stack([v[0] for v in vset[i: i + batch]])).cuda())
                outs += [(a, b) for a, b in zip(o["reg_onset_output"].float().cpu().numpy(), o["frame_output"].float().cpu().numpy())]
        for th in (0.2, 0.3, 0.4, 0.5):
            tp = ne = nr = 0
            for (on, fr), (_, notes, t0) in zip(outs, vset):
                est = peaks(on, fr, th)
                est = [(t, p) for t, p, _ in est if 0.05 <= t < SEG - 0.1]
                ref = [(n[0] - t0, int(n[2])) for n in notes]
                ne, nr = ne + len(est), nr + len(ref)
                if est and ref:
                    iv = lambda v: np.array([[t, t + 0.1] for t, _ in v])
                    hz = lambda v: np.array([440 * 2 ** ((p - 69) / 12) for _, p in v])
                    tp += len(mir_eval.transcription.match_notes(iv(ref), hz(ref), iv(est), hz(est), offset_ratio=None))
            score[th] = round(200 * tp / max(1, ne + nr), 2)
        net.train()
        return score

    print("시작 전", check(), flush=True)
    best, t, agg = -1.0, time.time(), np.zeros(4)
    log = []
    for step in range(1, steps + 1):
        x, on, off, fr, vel, at = (v.cuda(non_blocking=True) for v in next(dl))
        with torch.autocast("cuda", dtype=torch.float16):
            o = net(x)
        n = min(on.shape[1], o["frame_output"].shape[1])
        cut = lambda k: o[k][:, :n].float().clamp(1e-7, 1 - 1e-7)
        w = 1 + 4 * (on[:, :n] > 0).float()
        ls = (bce(cut("reg_onset_output"), on[:, :n], weight=w), bce(cut("reg_offset_output"), off[:, :n]),
              bce(cut("frame_output"), fr[:, :n]),
              (bce(cut("velocity_output"), vel[:, :n], reduction="none") * at[:, :n]).sum() / at[:, :n].sum().clamp(min=1) * 0.02)
        loss = sum(ls)
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.unscale_(opt)
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        scaler.step(opt)
        scaler.update()
        sched.step()
        with torch.no_grad():
            keep = min(0.999, step / (step + 10))
            for k, v in net.state_dict().items():
                if v.is_floating_point():
                    ema[k].lerp_(v, 1 - keep)
                else:
                    ema[k].copy_(v)
        if step % 100 == 0:
            agg = [round(float(v), 5) for v in ls]
            print(step, agg, f"{(time.time() - t) / 100:.2f}s/step", flush=True)
            t = time.time()
        if step % every == 0 or step == steps:
            s = check()
            log.append([step, s])
            print("검증", step, s, flush=True)
            torch.save({"model": ema}, run / "last.pth")
            if max(s.values()) > best:
                best = max(s.values())
                shutil.copy(run / "last.pth", run / "best.pth")
            (run / "log.json").write_text(json.dumps(log))
            vol.commit()
            t = time.time()
    print("끝", best, flush=True)


def peaks(on, fr, th: float, frame_th: float = 0.1) -> list:
    """시작 세기가 봉우리인 칸 → (시각 초, 음, 세기). 시각은 좌우 칸으로 보간."""
    import numpy as np
    out = []
    mid = on[1:-1]
    i, k = np.where((mid >= th) & (mid >= on[:-2]) & (mid > on[2:]))
    for a, b in zip(i + 1, k):
        l, c, r = on[a - 1, b], on[a, b], on[a + 1, b]
        d = (r - l) / (c - min(l, r) + 1e-9) / 2
        out.append(((a + float(np.clip(d, -0.5, 0.5))) / FPS, int(b) + LOW, float(c)))
    return sorted(out)
