import argparse
from pathlib import Path

from extractor import ExtractOptions, run_pipeline, ExtractionError


def main():
    parser = argparse.ArgumentParser(description="Proben Extractor CLI")
    parser.add_argument("--playbacks", required=True, help="Ordner mit Playback-Audiofiles")
    parser.add_argument("--video", required=True, help="Probe-Video Datei")
    parser.add_argument("--output", required=True, help="Zielordner fuer Clips")
    parser.add_argument("--pre", type=float, default=10.0, help="Vorlauf in Sekunden")
    parser.add_argument("--post", type=float, default=10.0, help="Nachlauf in Sekunden")
    parser.add_argument("--disable-roll", action="store_true", help="Vorlauf/Nachlauf deaktivieren")
    parser.add_argument("--min-coverage", type=float, default=0.5, help="Min. Coverage")
    parser.add_argument("--min-score", type=float, default=0.35, help="Min. Score")
    args = parser.parse_args()

    opts = ExtractOptions(
        pre_roll_sec=args.pre,
        post_roll_sec=args.post,
        enable_roll=not args.disable_roll,
        min_coverage=args.min_coverage,
        min_score=args.min_score,
    )

    try:
        created = run_pipeline(
            Path(args.playbacks).expanduser(),
            Path(args.video).expanduser(),
            Path(args.output).expanduser(),
            opts,
            progress_cb=lambda m: print(m, flush=True),
        )
    except ExtractionError as e:
        raise SystemExit(str(e))

    print(f"Fertig. {len(created)} Clips erstellt.")


if __name__ == "__main__":
    main()
