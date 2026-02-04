import os
import json
import hashlib
import subprocess
from datetime import datetime, timezone
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
import librosa
from scipy.signal import find_peaks


@dataclass
class MatchResult:
    playback_path: Path
    start_sec: float
    end_sec: float
    score: float
    coverage: float
    occurrence_index: int

    def to_dict(self) -> dict:
        return {
            "playback_path": str(self.playback_path),
            "start_sec": self.start_sec,
            "end_sec": self.end_sec,
            "score": self.score,
            "coverage": self.coverage,
            "occurrence_index": self.occurrence_index,
        }

    @staticmethod
    def from_dict(data: dict) -> "MatchResult":
        return MatchResult(
            playback_path=Path(data["playback_path"]),
            start_sec=float(data["start_sec"]),
            end_sec=float(data["end_sec"]),
            score=float(data["score"]),
            coverage=float(data["coverage"]),
            occurrence_index=int(data["occurrence_index"]),
        )


@dataclass
class ExtractOptions:
    pre_roll_sec: float = 10.0
    post_roll_sec: float = 10.0
    enable_roll: bool = True
    min_coverage: float = 0.6
    min_score: float = 0.45
    min_gap_sec: float = 15.0
    min_clip_duration_sec: float = 90.0
    min_peak_ratio: float = 3.0
    min_peak_z: float = 6.0
    min_relative_to_best: float = 0.85
    min_peak_z: float = 4.0
    min_peak_prominence: float = 4.0
    video_bitrate_mbps: float = 20.0
    sample_rate: int = 22050
    hop_length: int = 512


class ExtractionError(Exception):
    pass


def _cache_dir() -> Path:
    d = Path(__file__).parent / ".cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _signature(video_path: Path, playback_paths: List[Path], options: ExtractOptions) -> str:
    h = hashlib.sha1()
    vstat = video_path.stat()
    h.update(str(video_path).encode())
    h.update(str(vstat.st_mtime).encode())
    h.update(str(vstat.st_size).encode())
    for p in playback_paths:
        try:
            st = p.stat()
            h.update(p.name.encode())
            h.update(str(st.st_mtime).encode())
            h.update(str(st.st_size).encode())
        except FileNotFoundError:
            continue
    # matching-relevant options
    h.update(str(options.min_coverage).encode())
    h.update(str(options.min_score).encode())
    h.update(str(options.min_gap_sec).encode())
    h.update(str(options.min_clip_duration_sec).encode())
    h.update(str(options.min_peak_z).encode())
    h.update(str(options.min_peak_prominence).encode())
    h.update(str(options.min_relative_to_best).encode())
    h.update(str(options.sample_rate).encode())
    h.update(str(options.hop_length).encode())
    return h.hexdigest()


def _cache_path(sig: str) -> Path:
    return _cache_dir() / f"matches_{sig}.json"


def _load_cache(sig: str) -> List[MatchResult]:
    path = _cache_path(sig)
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    return [MatchResult.from_dict(d) for d in data.get("matches", [])]


def _save_cache(sig: str, matches: List[MatchResult]) -> None:
    path = _cache_path(sig)
    payload = {"matches": [m.to_dict() for m in matches]}
    path.write_text(json.dumps(payload, indent=2))


def _run(cmd: List[str]) -> None:
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise ExtractionError(f"Command failed: {' '.join(cmd)}\n{result.stderr.strip()}")


def _video_date_prefix(video_path: Path) -> str:
    # Try creation_time from metadata
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format_tags=creation_time",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if result.returncode == 0:
            ts = result.stdout.strip()
            if ts:
                # Normalize ISO timestamps like 2025-01-26T10:22:33.000000Z
                ts = ts.replace("Z", "+00:00")
                dt = datetime.fromisoformat(ts)
                return dt.strftime("%y%m%d")
    except Exception:
        pass
    # Fallback: file mtime (local)
    try:
        dt = datetime.fromtimestamp(video_path.stat().st_mtime, tz=timezone.utc)
        return dt.strftime("%y%m%d")
    except Exception:
        return "000000"

def _extract_audio(input_path: Path, output_wav: Path, sample_rate: int) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-vn",
        str(output_wav),
    ]
    _run(cmd)


def _load_features(wav_path: Path, sample_rate: int, hop_length: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    y, sr = librosa.load(wav_path, sr=sample_rate, mono=True)
    if y.size == 0:
        raise ExtractionError(f"Audio empty: {wav_path}")
    chroma = librosa.feature.chroma_cens(y=y, sr=sr, hop_length=hop_length)
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20, hop_length=hop_length)
    onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop_length)

    chroma = chroma.T
    mfcc = mfcc.T
    c_norms = np.linalg.norm(chroma, axis=1, keepdims=True)
    chroma = np.divide(chroma, c_norms, out=np.zeros_like(chroma), where=c_norms > 0)
    m_norms = np.linalg.norm(mfcc, axis=1, keepdims=True)
    mfcc = np.divide(mfcc, m_norms, out=np.zeros_like(mfcc), where=m_norms > 0)
    frames_per_sec = sr / hop_length
    return chroma, mfcc, onset, frames_per_sec


def _downsample_to_seconds(chroma: np.ndarray, frames_per_sec: float) -> np.ndarray:
    if frames_per_sec <= 0:
        return chroma
    step = int(round(frames_per_sec))
    if step <= 1:
        return chroma
    num_frames = chroma.shape[0]
    num_secs = num_frames // step
    if num_secs <= 0:
        return chroma
    trimmed = chroma[: num_secs * step]
    reshaped = trimmed.reshape(num_secs, step, chroma.shape[1])
    per_sec = reshaped.mean(axis=1)
    norms = np.linalg.norm(per_sec, axis=1, keepdims=True)
    per_sec = np.divide(per_sec, norms, out=np.zeros_like(per_sec), where=norms > 0)
    return per_sec


def _similarity_series(video_feats: np.ndarray, playback_feats: np.ndarray) -> np.ndarray:
    # video_feats: N x 12, playback_feats: T x 12
    if playback_feats.shape[0] > video_feats.shape[0]:
        return np.array([])
    # Correlate each chroma bin and sum
    sims = None
    for c in range(video_feats.shape[1]):
        corr = np.correlate(video_feats[:, c], playback_feats[:, c], mode="valid")
        if sims is None:
            sims = corr
        else:
            sims += corr
    sims = sims / playback_feats.shape[0]
    return sims


def _find_occurrences_from_sims(
    sims: np.ndarray,
    playback_len: int,
    min_gap_sec: float,
    min_peak_z: float,
    min_peak_prominence: float,
) -> List[Tuple[int, float]]:
    if sims.size == 0:
        return []
    peaks, props = find_peaks(
        sims,
        distance=max(1, int(min_gap_sec)),
        prominence=min_peak_prominence,
        height=min_peak_z,
    )
    occurrences: List[Tuple[int, float]] = []
    if peaks.size == 0:
        return occurrences
    heights = props.get("peak_heights", [])
    for p, h in zip(peaks, heights):
        occurrences.append((int(p), float(h)))
    return occurrences


def _coverage(video_feats: np.ndarray, playback_feats: np.ndarray, start_idx: int) -> float:
    segment = video_feats[start_idx : start_idx + playback_feats.shape[0]]
    if segment.shape[0] != playback_feats.shape[0]:
        return 0.0
    per_frame = np.sum(segment * playback_feats, axis=1)
    return float(np.mean(per_frame > 0.55))

def _zscore(sims: np.ndarray) -> np.ndarray:
    if sims.size == 0:
        return sims
    return (sims - sims.mean()) / (sims.std() + 1e-6)

def match_playbacks(
    video_wav: Path,
    playback_paths: List[Path],
    options: ExtractOptions,
    progress_cb=None,
    match_cb=None,
    should_stop_cb=None,
) -> List[MatchResult]:
    v_chroma, v_mfcc, v_onset, fps = _load_features(video_wav, options.sample_rate, options.hop_length)
    video_chroma = _downsample_to_seconds(v_chroma, fps)
    video_mfcc = _downsample_to_seconds(v_mfcc, fps)

    step = int(round(fps))
    v_on = v_onset[: (len(v_onset) // step) * step]
    v_on = v_on.reshape(-1, step).mean(axis=1)
    v_on = (v_on - v_on.mean()) / (v_on.std() + 1e-6)

    matches: List[MatchResult] = []
    skipped = 0
    total = len(playback_paths)
    for idx, playback_path in enumerate(playback_paths, start=1):
        if should_stop_cb and should_stop_cb():
            if progress_cb:
                progress_cb("Scan abgebrochen, wechsle zur Vorschau...")
            break
        if progress_cb:
            progress_cb(f"Matching {idx}/{total}: {playback_path.name} (found {len(matches)} so far)")
        with tempfile.TemporaryDirectory() as tmpdir:
            playback_wav = Path(tmpdir) / f"{playback_path.stem}.wav"
            _extract_audio(playback_path, playback_wav, options.sample_rate)
            p_chroma, p_mfcc, p_onset, fps_p = _load_features(playback_wav, options.sample_rate, options.hop_length)
            playback_chroma = _downsample_to_seconds(p_chroma, fps_p)
            playback_mfcc = _downsample_to_seconds(p_mfcc, fps_p)
            step_p = int(round(fps_p))
            p_on = p_onset[: (len(p_onset) // step_p) * step_p]
            p_on = p_on.reshape(-1, step_p).mean(axis=1) if p_on.size else np.array([])
            if p_on.size:
                p_on = (p_on - p_on.mean()) / (p_on.std() + 1e-6)

        sc = _similarity_series(video_chroma, playback_chroma)
        sm = _similarity_series(video_mfcc, playback_mfcc)
        if p_on.size == 0 or v_on.size < p_on.size:
            so = np.array([])
        else:
            so = np.correlate(v_on, p_on, mode="valid") / max(1, len(p_on))

        min_len = min(sc.size, sm.size, so.size) if sc.size and sm.size and so.size else 0
        if min_len == 0:
            skipped += 1
            if progress_cb:
                progress_cb(f"Skip {playback_path.name}: insufficient features")
            continue

        scz = _zscore(sc[:min_len])
        smz = _zscore(sm[:min_len])
        soz = _zscore(so[:min_len])
        sims = 0.5 * scz + 0.3 * smz + 0.2 * soz
        best_idx = int(sims.argmax()) if sims.size else -1
        best_score = float(sims[best_idx]) if best_idx >= 0 else 0.0
        if progress_cb:
            progress_cb(
                f"Best z {best_score:.2f} ({playback_path.name})"
            )

        if best_score < options.min_peak_z:
            skipped += 1
            if progress_cb:
                progress_cb(f"Skip {playback_path.name}: weak match")
            continue

        occurrences = _find_occurrences_from_sims(
            sims,
            playback_len=playback_chroma.shape[0],
            min_gap_sec=options.min_gap_sec,
            min_peak_z=options.min_peak_z,
            min_peak_prominence=options.min_peak_prominence,
        )
        if not occurrences:
            skipped += 1
            if progress_cb:
                progress_cb(f"Skip {playback_path.name}: no peaks")
            continue
        best_occ = max(occurrences, key=lambda x: x[1])[1]
        for i, (occ_idx, score) in enumerate(occurrences, start=1):
            if score < best_occ * options.min_relative_to_best:
                skipped += 1
                continue
            coverage = _coverage(video_chroma, playback_chroma, occ_idx)
            if coverage < options.min_coverage:
                skipped += 1
                continue
            start_sec = float(occ_idx)
            end_sec = float(occ_idx + playback_chroma.shape[0])
            if (end_sec - start_sec) < options.min_clip_duration_sec:
                skipped += 1
                continue
            matches.append(
                MatchResult(
                    playback_path=playback_path,
                    start_sec=start_sec,
                    end_sec=end_sec,
                    score=score,
                    coverage=coverage,
                    occurrence_index=i,
                )
            )
            if match_cb:
                match_cb(len(matches))
        if progress_cb:
            progress_cb(f"Done {idx}/{total}: {playback_path.name} (found {len(matches)}, skipped {skipped})")
    return matches


def extract_clips(
    video_path: Path,
    output_dir: Path,
    matches: List[MatchResult],
    options: ExtractOptions,
) -> List[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    created: List[Path] = []
    date_prefix = _video_date_prefix(video_path)

    for match in matches:
        base = match.playback_path.stem
        if match.occurrence_index > 1:
            base = f"{base}_take{match.occurrence_index}"

        pre = options.pre_roll_sec if options.enable_roll else 0.0
        post = options.post_roll_sec if options.enable_roll else 0.0

        start = max(0.0, match.start_sec - pre)
        duration = (match.end_sec - match.start_sec) + pre + post

        output_path = output_dir / f"{date_prefix}_{base}.mp4"
        v_bitrate = max(1.0, float(options.video_bitrate_mbps))
        # Loudness normalization (linear, 2-pass is not possible inline, so we approximate with loudnorm linear)
        audio_filter = "loudnorm=I=-16:TP=-1.0:LRA=11:linear=true"
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{start:.2f}",
            "-i",
            str(video_path),
            "-t",
            f"{duration:.2f}",
            "-c:v",
            "libx264",
            "-b:v",
            f"{v_bitrate:.2f}M",
            "-maxrate",
            f"{v_bitrate:.2f}M",
            "-bufsize",
            f"{v_bitrate*2:.2f}M",
            "-af",
            audio_filter,
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
        _run(cmd)
        created.append(output_path)

    return created


def run_matching(
    playback_dir: Path,
    video_path: Path,
    options: ExtractOptions,
    progress_cb=None,
    use_cache: bool = True,
    match_cb=None,
    should_stop_cb=None,
) -> List[MatchResult]:
    if not playback_dir.is_dir():
        raise ExtractionError(f"Playback folder not found: {playback_dir}")
    if not video_path.is_file():
        raise ExtractionError(f"Video file not found: {video_path}")

    playback_paths = sorted(
        [p for p in playback_dir.iterdir() if p.suffix.lower() in {".wav", ".mp3", ".m4a", ".aiff", ".flac"}]
    )
    if not playback_paths:
        raise ExtractionError("No audio files found in playback folder.")

    sig = _signature(video_path, playback_paths, options)
    if use_cache:
        cached = _load_cache(sig)
        if cached:
            if progress_cb:
                progress_cb(f"Cache geladen: {len(cached)} Matches")
            return cached

    with tempfile.TemporaryDirectory() as tmpdir:
        video_wav = Path(tmpdir) / "video_audio.wav"
        if progress_cb:
            progress_cb("Extracting video audio...")
        _extract_audio(video_path, video_wav, options.sample_rate)
        if progress_cb:
            progress_cb("Matching playbacks...")
        matches = match_playbacks(
            video_wav,
            playback_paths,
            options,
            progress_cb=progress_cb,
            match_cb=match_cb,
            should_stop_cb=should_stop_cb,
        )

    if not matches:
        if should_stop_cb and should_stop_cb():
            return []
        raise ExtractionError("No matches found with current thresholds.")

    matches.sort(key=lambda m: (m.start_sec, m.playback_path.name))
    if use_cache:
        _save_cache(sig, matches)
    return matches


def run_pipeline(
    playback_dir: Path,
    video_path: Path,
    output_dir: Path,
    options: ExtractOptions,
    progress_cb=None,
) -> List[Path]:
    matches = run_matching(
        playback_dir,
        video_path,
        options,
        progress_cb=progress_cb,
    )
    if progress_cb:
        progress_cb(f"Creating {len(matches)} clips...")
    return extract_clips(video_path, output_dir, matches, options)
