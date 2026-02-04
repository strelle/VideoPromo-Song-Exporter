#!/usr/bin/env python3
import argparse
import json
import subprocess
from pathlib import Path


def _run(cmd):
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip())
    return result


def _analyze_loudness(path: Path, target_i: float, tp: float, lra: float):
    cmd = [
        "ffmpeg",
        "-i",
        str(path),
        "-af",
        f"loudnorm=I={target_i}:TP={tp}:LRA={lra}:print_format=json",
        "-f",
        "null",
        "-",
    ]
    result = _run(cmd)
    # ffmpeg prints JSON to stderr
    text = result.stderr
    start = text.rfind("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise RuntimeError("Failed to parse loudnorm analysis")
    data = json.loads(text[start : end + 1])
    return data


def _normalize_file(path: Path, out_path: Path, target_i: float, tp: float, lra: float):
    data = _analyze_loudness(path, target_i, tp, lra)
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(path),
        "-c:v",
        "copy",
        "-af",
        (
            "loudnorm="
            f"I={target_i}:TP={tp}:LRA={lra}:"
            f"measured_I={data['input_i']}:"
            f"measured_TP={data['input_tp']}:"
            f"measured_LRA={data['input_lra']}:"
            f"measured_thresh={data['input_thresh']}:"
            f"offset={data['target_offset']}:"
            "linear=true:print_format=summary"
        ),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    _run(cmd)


def main():
    ap = argparse.ArgumentParser(description="Normalize clips to -16 LUFS (linear).")
    ap.add_argument("--input", required=True, help="Input folder with clips")
    ap.add_argument("--output", required=True, help="Output folder")
    ap.add_argument("--target", type=float, default=-16.0, help="Target LUFS")
    ap.add_argument("--tp", type=float, default=-1.0, help="True peak")
    ap.add_argument("--lra", type=float, default=11.0, help="Loudness range")
    args = ap.parse_args()

    inp = Path(args.input)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    files = [p for p in inp.iterdir() if p.suffix.lower() in {".mp4", ".mov", ".m4v"}]
    if not files:
        raise SystemExit("No clips found in input folder.")

    for p in files:
        out_path = out / p.name
        print(f"Normalizing {p.name} -> {out_path.name}")
        _normalize_file(p, out_path, args.target, args.tp, args.lra)


if __name__ == "__main__":
    main()
