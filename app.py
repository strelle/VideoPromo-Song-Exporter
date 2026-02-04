import threading
import subprocess
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path

from extractor import ExtractOptions, run_matching, extract_clips, ExtractionError


def _browse_folder(var):
    path = filedialog.askdirectory()
    if path:
        var.set(path)


def _browse_file(var):
    path = filedialog.askopenfilename(filetypes=[("Video files", "*.mp4 *.mov *.mkv *.m4v"), ("All files", "*")])
    if path:
        var.set(path)


def main():
    root = tk.Tk()
    root.title("VideoPromo Song Exporter")
    root.geometry("760x560")
    root.minsize(720, 520)

    playback_var = tk.StringVar()
    video_var = tk.StringVar()
    output_var = tk.StringVar()

    enable_roll_var = tk.BooleanVar(value=False)
    pre_var = tk.StringVar(value="10")
    post_var = tk.StringVar(value="10")

    min_cov_var = tk.StringVar(value="0.6")
    min_score_var = tk.StringVar(value="0.45")
    bitrate_var = tk.DoubleVar(value=8.0)
    cache_var = tk.BooleanVar(value=True)

    status_var = tk.StringVar(value="Bereit.")
    scan_state = {"stop": False}

    def set_status(msg):
        status_var.set(msg)
        root.update_idletasks()

    frm = tk.Frame(root, padx=12, pady=12)
    frm.pack(fill=tk.BOTH, expand=True)

    def row(label, var, browse_fn, r):
        tk.Label(frm, text=label).grid(row=r, column=0, sticky="w")
        tk.Entry(frm, textvariable=var, width=60).grid(row=r, column=1, sticky="we", padx=6)
        tk.Button(frm, text="Auswählen", command=browse_fn).grid(row=r, column=2, sticky="e")

    row("Playbacks Ordner", playback_var, lambda: _browse_folder(playback_var), 0)
    row("Video Datei", video_var, lambda: _browse_file(video_var), 1)
    row("Ziel Ordner", output_var, lambda: _browse_folder(output_var), 2)

    opts_frame = tk.LabelFrame(frm, text="Optionen", padx=8, pady=8)
    opts_frame.grid(row=3, column=0, columnspan=3, sticky="we", pady=10)

    tk.Checkbutton(opts_frame, text="10s Vor-/Nachlauf aktiv", variable=enable_roll_var).grid(row=0, column=0, sticky="w")
    tk.Label(opts_frame, text="Vorlauf (s)").grid(row=1, column=0, sticky="w")
    tk.Entry(opts_frame, textvariable=pre_var, width=6).grid(row=1, column=1, sticky="w")
    tk.Label(opts_frame, text="Nachlauf (s)").grid(row=1, column=2, sticky="w")
    tk.Entry(opts_frame, textvariable=post_var, width=6).grid(row=1, column=3, sticky="w")

    tk.Label(opts_frame, text="Min. Coverage (>=0.5)").grid(row=2, column=0, sticky="w")
    tk.Entry(opts_frame, textvariable=min_cov_var, width=6).grid(row=2, column=1, sticky="w")
    tk.Label(opts_frame, text="Min. Score (>=0.35)").grid(row=2, column=2, sticky="w")
    tk.Entry(opts_frame, textvariable=min_score_var, width=6).grid(row=2, column=3, sticky="w")

    tk.Label(opts_frame, text="Qualitaet (Mbit/s)").grid(row=3, column=0, sticky="w")
    tk.Scale(
        opts_frame,
        from_=4.0,
        to=20.0,
        resolution=1.0,
        orient=tk.HORIZONTAL,
        variable=bitrate_var,
        length=240,
    ).grid(row=3, column=1, columnspan=3, sticky="w")

    tk.Checkbutton(opts_frame, text="Cache verwenden", variable=cache_var).grid(row=4, column=0, sticky="w")
    tk.Button(opts_frame, text="Cache loeschen", command=lambda: _clear_cache()).grid(row=4, column=2, sticky="w")

    frm.columnconfigure(1, weight=1)
    frm.rowconfigure(4, weight=1)
    opts_frame.columnconfigure(4, weight=1)

    log = tk.Text(frm, height=12)
    log.grid(row=4, column=0, columnspan=3, sticky="nsew")

    def log_line(msg):
        log.insert(tk.END, msg + "\n")
        log.see(tk.END)
        set_status(msg)

    def _clear_cache():
        try:
            cache_dir = Path(__file__).parent / ".cache"
            if cache_dir.exists():
                for p in cache_dir.glob("*"):
                    p.unlink()
            log_line("Cache geloescht.")
        except Exception as e:
            log_line(f"Cache loeschen fehlgeschlagen: {e}")

    def _get_video_duration(video_path: Path) -> float:
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(video_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            if result.returncode != 0:
                return 0.0
            return float(result.stdout.strip())
        except Exception:
            return 0.0

    def _show_preview(matches, duration_sec: float):
        preview = tk.Toplevel(root)
        preview.title("Vorschau der Matches")
        preview.geometry("820x520")
        preview.minsize(780, 500)

        info = tk.Label(preview, text=f"{len(matches)} Matches gefunden. Export starten?")
        info.pack(anchor="w", padx=12, pady=8)

        canvas = tk.Canvas(preview, height=140, bg="#f5f5f5")
        canvas.pack(fill=tk.X, padx=12)

        rect_map = {}
        if duration_sec > 0:
            w = 700
            row_h = 20
            pad_y = 10
            # assign rows to avoid overlaps
            intervals = sorted([(i, m.start_sec, m.end_sec) for i, m in enumerate(matches)], key=lambda x: x[1])
            rows = []  # list of end times
            row_for = {}
            for idx, s, e in intervals:
                placed = False
                for r, endt in enumerate(rows):
                    if s >= endt:
                        rows[r] = e
                        row_for[idx] = r
                        placed = True
                        break
                if not placed:
                    rows.append(e)
                    row_for[idx] = len(rows) - 1
            h = pad_y * 2 + max(1, len(rows)) * row_h
            canvas.config(width=w, height=h)
            canvas.create_line(10, h - pad_y, w - 10, h - pad_y, fill="#cccccc", width=1)
            for i, m in enumerate(matches):
                r = row_for.get(i, 0)
                y1 = pad_y + r * row_h
                y2 = y1 + row_h - 4
                x1 = 10 + (w - 20) * (m.start_sec / duration_sec)
                x2 = 10 + (w - 20) * (m.end_sec / duration_sec)
                rect = canvas.create_rectangle(x1, y1, x2, y2, fill="#6aa9ff", outline="")
                rect_map[rect] = i

        listbox = tk.Listbox(preview, height=10, width=110, selectmode=tk.EXTENDED)
        for m in matches:
            dur = m.end_sec - m.start_sec
            listbox.insert(
                tk.END,
                f"{m.playback_path.name} | {m.start_sec:.1f}s - {m.end_sec:.1f}s | {dur/60:.2f} min | score {m.score:.3f} | cov {m.coverage:.2f}",
            )
        listbox.pack(fill=tk.BOTH, expand=True, padx=12, pady=8)
        listbox.select_set(0, tk.END)

        decision = {"ok": False, "selected": None}

        def _sync_from_listbox():
            if not listbox.winfo_exists():
                return
            selected = set(listbox.curselection())
            for rect_id, idx in rect_map.items():
                if idx in selected:
                    canvas.itemconfigure(rect_id, fill="#6aa9ff")
                else:
                    canvas.itemconfigure(rect_id, fill="#c0c0c0")

        def _toggle_from_canvas(event):
            if not listbox.winfo_exists():
                return
            item = canvas.find_closest(event.x, event.y)
            if not item:
                return
            rect_id = item[0]
            if rect_id not in rect_map:
                return
            idx = rect_map[rect_id]
            if idx in listbox.curselection():
                listbox.select_clear(idx)
            else:
                listbox.select_set(idx)
            _sync_from_listbox()

        def _on_listbox_select(event):
            _sync_from_listbox()

        canvas.bind("<Button-1>", _toggle_from_canvas)
        listbox.bind("<<ListboxSelect>>", _on_listbox_select)

        def _base_name(path_name: str) -> str:
            name = Path(path_name).stem
            # remove common variant tags
            variants = ["egbert", "drumless", "vocal", "instrumental", "instrumantal", "backing", "playback"]
            changed = True
            while changed:
                changed = False
                if name.endswith(")"):
                    i = name.rfind("(")
                    if i != -1:
                        tag = name[i + 1 : -1].strip().lower()
                        if any(v in tag for v in variants):
                            name = name[:i].strip()
                            changed = True
            return name

        def _select_best_per_song():
            # choose highest score per base name
            best_idx = {}
            for i, m in enumerate(matches):
                key = _base_name(m.playback_path.name)
                if key not in best_idx or m.score > matches[best_idx[key]].score:
                    best_idx[key] = i
            listbox.select_clear(0, tk.END)
            for i in best_idx.values():
                listbox.select_set(i)
            _sync_from_listbox()

        def _delete_selected():
            if not listbox.winfo_exists():
                return
            selected = list(listbox.curselection())
            if not selected:
                return
            for idx in sorted(selected, reverse=True):
                listbox.delete(idx)
                matches.pop(idx)
            canvas.delete("all")
            rect_map.clear()
            if duration_sec > 0 and matches:
                w = 700
                row_h = 20
                pad_y = 10
                intervals = sorted([(i, m.start_sec, m.end_sec) for i, m in enumerate(matches)], key=lambda x: x[1])
                rows = []
                row_for = {}
                for i, s, e in intervals:
                    placed = False
                    for r, endt in enumerate(rows):
                        if s >= endt:
                            rows[r] = e
                            row_for[i] = r
                            placed = True
                            break
                    if not placed:
                        rows.append(e)
                        row_for[i] = len(rows) - 1
                h = pad_y * 2 + max(1, len(rows)) * row_h
                canvas.config(width=w, height=h)
                canvas.create_line(10, h - pad_y, w - 10, h - pad_y, fill="#cccccc", width=1)
                for i, m in enumerate(matches):
                    r = row_for.get(i, 0)
                    y1 = pad_y + r * row_h
                    y2 = y1 + row_h - 4
                    x1 = 10 + (w - 20) * (m.start_sec / duration_sec)
                    x2 = 10 + (w - 20) * (m.end_sec / duration_sec)
                    rect = canvas.create_rectangle(x1, y1, x2, y2, fill="#6aa9ff", outline="")
                    rect_map[rect] = i
            listbox.select_set(0, tk.END)
            _sync_from_listbox()

        def _confirm():
            decision["ok"] = True
            decision["selected"] = list(listbox.curselection())
            preview.destroy()

        def _cancel():
            decision["ok"] = False
            preview.destroy()

        btns = tk.Frame(preview)
        btns.pack(fill=tk.X, padx=12, pady=8)
        left = tk.Frame(btns)
        left.pack(side=tk.LEFT)
        right = tk.Frame(btns)
        right.pack(side=tk.RIGHT)
        tk.Button(left, text="Alle", command=lambda: listbox.select_set(0, tk.END)).pack(side=tk.LEFT, padx=6)
        tk.Button(left, text="Keine", command=lambda: listbox.select_clear(0, tk.END)).pack(side=tk.LEFT, padx=6)
        tk.Button(left, text="Nur beste pro Song", command=_select_best_per_song).pack(side=tk.LEFT, padx=6)
        tk.Button(left, text="Loeschen", command=_delete_selected).pack(side=tk.LEFT, padx=6)
        tk.Button(right, text="Abbrechen", command=_cancel).pack(side=tk.RIGHT, padx=6)
        tk.Button(right, text="Export starten", command=_confirm).pack(side=tk.RIGHT)

        preview.transient(root)
        preview.grab_set()
        root.wait_window(preview)
        if not decision["ok"]:
            return None
        selected = decision["selected"] or []
        if not selected:
            return []
        return [matches[i] for i in selected]

    def run():
        try:
            playback_dir = Path(playback_var.get()).expanduser()
            video_path = Path(video_var.get()).expanduser()
            output_dir = Path(output_var.get()).expanduser()

            if not video_path.is_file():
                raise ExtractionError(f"Video file not found: {video_path}")

            opts = ExtractOptions(
                pre_roll_sec=float(pre_var.get()),
                post_roll_sec=float(post_var.get()),
                enable_roll=bool(enable_roll_var.get()),
                min_coverage=float(min_cov_var.get()),
                min_score=float(min_score_var.get()),
                video_bitrate_mbps=float(bitrate_var.get()),
            )

            def progress_cb(msg):
                log_line(msg)

            def match_cb(count):
                def _ui():
                    if count > 0:
                        skip_btn.config(state=tk.NORMAL)
                root.after(0, _ui)

            def should_stop_cb():
                return scan_state["stop"]

            matches = run_matching(
                playback_dir,
                video_path,
                opts,
                progress_cb=progress_cb,
                use_cache=cache_var.get(),
                match_cb=match_cb,
                should_stop_cb=should_stop_cb,
            )
            if not matches:
                log_line("Keine Matches gefunden.")
                return
            duration_sec = _get_video_duration(video_path)
            selected_matches = _show_preview(matches, duration_sec)
            if selected_matches is None:
                log_line("Export abgebrochen.")
                return
            if not selected_matches:
                log_line("Keine Matches ausgewaehlt.")
                return
            log_line(f"Export gestartet: {len(selected_matches)} Clips...")
            created = extract_clips(video_path, output_dir, selected_matches, opts)
            log_line(f"Fertig. {len(created)} Clips erstellt.")
            messagebox.showinfo("Fertig", f"{len(created)} Clips erstellt.")
        except ExtractionError as e:
            log_line(str(e))
            messagebox.showerror("Fehler", str(e))
        except Exception as e:
            log_line(f"Unerwarteter Fehler: {e}")
            messagebox.showerror("Fehler", str(e))
        finally:
            run_btn.config(state=tk.NORMAL)
            skip_btn.config(state=tk.DISABLED)

    def start_run():
        run_btn.config(state=tk.DISABLED)
        scan_state["stop"] = False
        skip_btn.config(state=tk.DISABLED)
        threading.Thread(target=run, daemon=True).start()

    def stop_and_preview():
        scan_state["stop"] = True
        log_line("Abbruch gewuenscht: wechsle zur Vorschau sobald moeglich.")

    btns_main = tk.Frame(frm)
    btns_main.grid(row=5, column=2, sticky="e", pady=8)
    skip_btn = tk.Button(btns_main, text="Zur Vorschau", command=stop_and_preview, state=tk.DISABLED)
    skip_btn.pack(side=tk.LEFT, padx=6)
    run_btn = tk.Button(btns_main, text="Start", command=start_run)
    run_btn.pack(side=tk.LEFT)

    status = tk.Label(frm, textvariable=status_var, anchor="w")
    status.grid(row=5, column=0, columnspan=2, sticky="we")

    # Prefill with user-provided paths (if exist)
    playback_var.set("/Users/strelle/Desktop/Proben Extractor/Trainingsmaterial/Playbacks Neu 2026")
    video_var.set("")
    output_var.set("/Users/strelle/Desktop/Proben Extractor/Final Clips")

    root.mainloop()


if __name__ == "__main__":
    main()
