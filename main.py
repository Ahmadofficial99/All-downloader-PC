import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
import imageio_ffmpeg
import requests
import yt_dlp
from PIL import Image, ImageDraw

try:
    from version_info import APP_VERSION_CODE
except Exception:
    APP_VERSION_CODE = 0

GITHUB_RELEASE_PAGE = "https://github.com/Ahmadofficial99/All-downloader-PC/releases/tag/latest"
GITHUB_EXE_URL = "https://github.com/Ahmadofficial99/All-downloader-PC/releases/download/latest/AhmadDownloader.exe"

APP_DIR = Path.home() / ".ahmad_downloader"
APP_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = APP_DIR / "config.json"
COOKIES_FILE = APP_DIR / "cookies.txt"
DOWNLOADED_IDS_FILE = APP_DIR / "downloaded_ids.txt"
DOWNLOADS_DIR = Path.home() / "Downloads" / "VideoDownloader"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_config(cfg: dict) -> None:
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    except Exception:
        pass


def load_downloaded_ids() -> set:
    if not DOWNLOADED_IDS_FILE.exists():
        return set()
    return {line.strip() for line in DOWNLOADED_IDS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}


def mark_downloaded(vid_id: str) -> None:
    if not vid_id:
        return
    with DOWNLOADED_IDS_FILE.open("a", encoding="utf-8") as f:
        f.write(vid_id.strip() + "\n")


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", name or "video").strip(" ._")
    return (cleaned[:60] or "video")


def center_crop_720p(img_path: str, width: int = 1280, height: int = 720) -> Image.Image:
    im = Image.open(img_path).convert("RGB")
    scale = max(width / im.width, height / im.height)
    nw, nh = max(width, int(im.width * scale)), max(height, int(im.height * scale))
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    left = max(0, (nw - width) // 2)
    top = max(0, (nh - height) // 2)
    return im.crop((left, top, left + width, top + height))


def get_audio_duration(audio_path: str) -> float:
    proc = subprocess.run(
        [FFMPEG_EXE, "-i", audio_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if m:
        h, mn, sec = int(m.group(1)), int(m.group(2)), float(m.group(3))
        return max(1.0, h * 3600 + mn * 60 + sec)
    return 180.0


class LocalBridgeHandler(BaseHTTPRequestHandler):
    app_ref = None

    def log_message(self, format, *args):
        return

    def _send_cors(self, status: int, body: str):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def do_OPTIONS(self):
        self._send_cors(200, '{"ok":true}')

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/download":
            qs = urllib.parse.parse_qs(parsed.query)
            url = (qs.get("url") or [""])[0].strip()
            if url and LocalBridgeHandler.app_ref is not None:
                LocalBridgeHandler.app_ref.after(0, lambda u=url: LocalBridgeHandler.app_ref.receive_external_url(u))
                self._send_cors(200, '{"status":"queued"}')
                return
        self._send_cors(400, '{"error":"missing url"}')


class AhmadDownloaderApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Ahmad Downloader PC")
        self.geometry("470x770")
        self.minsize(430, 680)
        self.configure(fg_color="#080D1A")

        self.config_data = load_config()
        self.is_busy = False
        self.cancel_flag = False
        self.active_proc = None
        self.current_mode = 0
        self.snow_image_path = None
        self.live_image_path = None
        self.live_audio_path = None

        self._build_ui()
        self._start_local_bridge()
        self.after(1500, lambda: self.check_for_updates(silent=True))

    def _build_ui(self):
        self.scroll = ctk.CTkScrollableFrame(self, fg_color="#080D1A")
        self.scroll.pack(fill="both", expand=True, padx=14, pady=14)

        # Header Card
        header = ctk.CTkFrame(self.scroll, fg_color="#131B2E", corner_radius=18, border_width=1, border_color="#22304D")
        header.pack(fill="x", pady=(0, 10))

        self.menu_btn = ctk.CTkButton(
            header, text="☰", width=42, height=42, corner_radius=12,
            fg_color="#1F2A44", hover_color="#2A3A5C", font=("Segoe UI", 17, "bold"),
            command=self._open_menu_dialog
        )
        self.menu_btn.pack(side="left", padx=12, pady=12)

        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left", fill="x", expand=True, padx=(0, 12), pady=10)
        self.header_title = ctk.CTkLabel(
            title_box, text="All-in-One Video Downloader",
            font=("Segoe UI", 16, "bold"), text_color="#F8FAFC", anchor="w"
        )
        self.header_title.pack(fill="x")
        self.header_sub = ctk.CTkLabel(
            title_box, text="TikTok • YouTube & Playlists • Shorts • YT Live",
            font=("Segoe UI", 11), text_color="#94A3B8", anchor="w"
        )
        self.header_sub.pack(fill="x")

        # Quick Mode Pill Tabs
        tab_bar = ctk.CTkFrame(self.scroll, fg_color="transparent")
        tab_bar.pack(fill="x", pady=(0, 10))
        self.tab_btns = []
        tab_specs = [
            ("Downloader", "#3B82F6", 0),
            ("Snow 720p", "#10B981", 1),
            ("M Shorts", "#8B5CF6", 2),
            ("YT Live", "#DC2626", 3),
        ]
        for label, color, idx in tab_specs:
            b = ctk.CTkButton(
                tab_bar, text=label, height=34, corner_radius=12,
                fg_color=color if idx == 0 else "#1F2A44",
                hover_color=color, font=("Segoe UI", 12, "bold"),
                command=lambda i=idx: self.switch_mode(i)
            )
            b.pack(side="left", expand=True, fill="x", padx=3)
            self.tab_btns.append((b, color))

        # Mode Frames
        self.mode_container = ctk.CTkFrame(self.scroll, fg_color="transparent")
        self.mode_container.pack(fill="x")

        self._build_downloader_card()
        self._build_snow_card()
        self._build_mshorts_card()
        self._build_ytlive_card()

        # Shared Progress Card
        prog_card = ctk.CTkFrame(self.scroll, fg_color="#131B2E", corner_radius=18, border_width=1, border_color="#22304D")
        prog_card.pack(fill="x", pady=(12, 6))

        prog_row = ctk.CTkFrame(prog_card, fg_color="transparent")
        prog_row.pack(fill="x", padx=14, pady=(14, 6))

        self.progress_bar = ctk.CTkProgressBar(prog_row, height=10, corner_radius=5, progress_color="#3B82F6")
        self.progress_bar.set(0)
        self.progress_bar.pack(side="left", fill="x", expand=True)

        self.cancel_btn = ctk.CTkButton(
            prog_row, text="Stop", width=68, height=30, corner_radius=10,
            fg_color="#EF4444", hover_color="#DC2626", font=("Segoe UI", 12, "bold"),
            command=self.cancel_task
        )

        self.status_label = ctk.CTkLabel(
            prog_card, text=f"Ready (v1.0.{APP_VERSION_CODE}). Saves to Downloads/VideoDownloader",
            font=("Segoe UI", 12), text_color="#94A3B8", anchor="w", wraplength=390, justify="left"
        )
        self.status_label.pack(fill="x", padx=14, pady=(2, 12))

        self.switch_mode(0)

    def _build_downloader_card(self):
        c = ctk.CTkFrame(self.mode_container, fg_color="#131B2E", corner_radius=18, border_width=1, border_color="#22304D")
        self.dl_card = c

        ctk.CTkLabel(c, text="Video Link(s), Playlist, or TikTok @Profile", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(16, 6))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", padx=16)

        self.url_box = ctk.CTkTextbox(row, height=74, corner_radius=12, fg_color="#1A243B", border_width=1, border_color="#2B3A5C", text_color="#F8FAFC")
        self.url_box.pack(side="left", fill="x", expand=True)

        ctk.CTkButton(
            row, text="Paste", width=68, height=44, corner_radius=12,
            fg_color="#25324D", hover_color="#314166", command=lambda: self._paste_to_textbox(self.url_box)
        ).pack(side="left", padx=(8, 0))

        ctk.CTkLabel(c, text="Quality / Format", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(14, 6))
        self.quality_var = ctk.StringVar(value="Fastest (Auto HD)")
        self.quality_menu = ctk.CTkOptionMenu(
            c, variable=self.quality_var,
            values=["Fastest (Auto HD)", "Best Quality (MP4)", "1080p Full HD", "720p HD", "480p", "Audio Only (MP3)"],
            height=42, corner_radius=12, fg_color="#1A243B", button_color="#25324D"
        )
        self.quality_menu.pack(fill="x", padx=16)

        self.next30_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            c, text="TikTok: Download next 30 from this video", variable=self.next30_var,
            text_color="#CBD5E1", fg_color="#3B82F6"
        ).pack(anchor="w", padx=16, pady=(12, 0))

        self.dl_btn = ctk.CTkButton(
            c, text="Download Video", height=48, corner_radius=14,
            fg_color="#3B82F6", hover_color="#2563EB", font=("Segoe UI", 14, "bold"),
            command=self.start_download
        )
        self.dl_btn.pack(fill="x", padx=16, pady=(14, 8))

        ctk.CTkButton(
            c, text="Cookies Manager (Import / Export / Chrome)", height=40, corner_radius=12,
            fg_color="#1E2942", hover_color="#2A3A5C", font=("Segoe UI", 12),
            command=self._open_cookies_dialog
        ).pack(fill="x", padx=16, pady=(0, 16))

    def _build_snow_card(self):
        c = ctk.CTkFrame(self.mode_container, fg_color="#131B2E", corner_radius=18, border_width=1, border_color="#22304D")
        self.snow_card = c

        ctk.CTkLabel(c, text="Song Link (YouTube / TikTok / etc.)", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(16, 6))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.snow_url_entry = ctk.CTkEntry(row, height=42, corner_radius=12, fg_color="#1A243B", border_color="#2B3A5C", placeholder_text="Paste song link here...")
        self.snow_url_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(row, text="Paste", width=68, height=42, corner_radius=12, fg_color="#25324D", command=lambda: self._paste_to_entry(self.snow_url_entry)).pack(side="left", padx=(8, 0))

        ctk.CTkLabel(c, text="Thumbnail / Background Image (16:9)", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(14, 6))
        self.snow_img_btn = ctk.CTkButton(c, text="Choose Thumbnail Image", height=42, corner_radius=12, fg_color="#1E2942", command=self._pick_snow_image)
        self.snow_img_btn.pack(fill="x", padx=16)
        self.snow_img_lbl = ctk.CTkLabel(c, text="No image selected yet", font=("Segoe UI", 11), text_color="#94A3B8")
        self.snow_img_lbl.pack(anchor="w", padx=16, pady=(4, 0))

        self.snow_btn = ctk.CTkButton(
            c, text="Export 720p Snow Video", height=48, corner_radius=14,
            fg_color="#10B981", hover_color="#059669", font=("Segoe UI", 14, "bold"),
            command=self.start_snow_video
        )
        self.snow_btn.pack(fill="x", padx=16, pady=(16, 16))

    def _build_mshorts_card(self):
        c = ctk.CTkFrame(self.mode_container, fg_color="#131B2E", corner_radius=18, border_width=1, border_color="#22304D")
        self.mshorts_card = c

        ctk.CTkLabel(c, text="YouTube Shorts Link", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(16, 6))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.mshorts_entry = ctk.CTkEntry(row, height=42, corner_radius=12, fg_color="#1A243B", border_color="#2B3A5C", placeholder_text="Paste YouTube Shorts link...")
        self.mshorts_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(row, text="Paste", width=68, height=42, corner_radius=12, fg_color="#25324D", command=lambda: self._paste_to_entry(self.mshorts_entry)).pack(side="left", padx=(8, 0))

        ctk.CTkLabel(c, text="Hue & Color Style", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(14, 6))
        self.mshorts_style_var = ctk.StringVar(value="Hue Shift + Vibrant")
        ctk.CTkOptionMenu(
            c, variable=self.mshorts_style_var,
            values=["Hue Shift + Vibrant", "Cool Blue Tone", "Warm Golden Tone", "Mirror + Color Shift"],
            height=42, corner_radius=12, fg_color="#1A243B", button_color="#25324D"
        ).pack(fill="x", padx=16)

        self.mshorts_mute_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(c, text="Mute Audio (Video Only)", variable=self.mshorts_mute_var, text_color="#CBD5E1", fg_color="#8B5CF6").pack(anchor="w", padx=16, pady=(12, 0))

        self.mshorts_btn = ctk.CTkButton(
            c, text="Download & Apply Color Effect", height=48, corner_radius=14,
            fg_color="#8B5CF6", hover_color="#7C3AED", font=("Segoe UI", 14, "bold"),
            command=self.start_mshorts
        )
        self.mshorts_btn.pack(fill="x", padx=16, pady=(14, 16))

    def _build_ytlive_card(self):
        c = ctk.CTkFrame(self.mode_container, fg_color="#131B2E", corner_radius=18, border_width=1, border_color="#22304D")
        self.ytlive_card = c

        ctk.CTkLabel(c, text="YouTube Stream Key (Saved Locally)", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(16, 6))
        self.live_key_entry = ctk.CTkEntry(c, height=42, corner_radius=12, fg_color="#1A243B", border_color="#2B3A5C", placeholder_text="Paste Stream Key (xxxx-xxxx-xxxx-xxxx)...")
        self.live_key_entry.pack(fill="x", padx=16)
        if self.config_data.get("yt_live_key"):
            self.live_key_entry.insert(0, self.config_data["yt_live_key"])

        ctk.CTkLabel(c, text="Song Link (or Pick Local Audio)", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(12, 6))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.pack(fill="x", padx=16)
        self.live_url_entry = ctk.CTkEntry(row, height=42, corner_radius=12, fg_color="#1A243B", border_color="#2B3A5C", placeholder_text="Paste song link...")
        self.live_url_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(row, text="Paste", width=68, height=42, corner_radius=12, fg_color="#25324D", command=lambda: self._paste_to_entry(self.live_url_entry)).pack(side="left", padx=(8, 0))

        self.live_audio_btn = ctk.CTkButton(c, text="Or Pick Local Audio (MP3 / M4A)", height=38, corner_radius=12, fg_color="#1E2942", command=self._pick_live_audio)
        self.live_audio_btn.pack(fill="x", padx=16, pady=(8, 0))
        self.live_audio_lbl = ctk.CTkLabel(c, text="No local audio picked (will use link)", font=("Segoe UI", 11), text_color="#94A3B8")
        self.live_audio_lbl.pack(anchor="w", padx=16, pady=(2, 0))

        ctk.CTkLabel(c, text="Thumbnail / Background Image (16:9)", font=("Segoe UI", 13, "bold"), text_color="#CBD5E1").pack(anchor="w", padx=16, pady=(10, 6))
        self.live_img_btn = ctk.CTkButton(c, text="Choose Thumbnail Image", height=42, corner_radius=12, fg_color="#1E2942", command=self._pick_live_image)
        self.live_img_btn.pack(fill="x", padx=16)
        self.live_img_lbl = ctk.CTkLabel(c, text="No image selected yet", font=("Segoe UI", 11), text_color="#94A3B8")
        self.live_img_lbl.pack(anchor="w", padx=16, pady=(2, 0))

        self.live_btn = ctk.CTkButton(
            c, text="Go Live (720p Snow Stream)", height=48, corner_radius=14,
            fg_color="#DC2626", hover_color="#B91C1C", font=("Segoe UI", 14, "bold"),
            command=self.start_yt_live
        )
        self.live_btn.pack(fill="x", padx=16, pady=(14, 16))

    def switch_mode(self, mode: int):
        self.current_mode = mode
        cards = [self.dl_card, self.snow_card, self.mshorts_card, self.ytlive_card]
        for idx, card in enumerate(cards):
            if idx == mode:
                card.pack(fill="x")
            else:
                card.pack_forget()
        for idx, (btn, active_color) in enumerate(self.tab_btns):
            btn.configure(fg_color=active_color if idx == mode else "#1F2A44")

        titles = [
            ("All-in-One Video Downloader", "TikTok • YouTube & Playlists • Shorts • Pinterest"),
            ("Snow Video Maker", "Song Link + Thumbnail → 720p Snowfall MP4"),
            ("M Shorts", "Shorts Link → Hue & Color Adjustment"),
            ("YT Live Studio", "Stream Key + Song + Thumbnail → 720p Live"),
        ]
        self.header_title.configure(text=titles[mode][0])
        self.header_sub.configure(text=titles[mode][1])

    def _paste_to_textbox(self, tb: ctk.CTkTextbox):
        try:
            txt = self.clipboard_get().strip()
            tb.delete("1.0", "end")
            tb.insert("1.0", txt)
        except Exception:
            pass

    def _paste_to_entry(self, entry: ctk.CTkEntry):
        try:
            txt = self.clipboard_get().strip()
            entry.delete(0, "end")
            entry.insert(0, txt)
        except Exception:
            pass

    def _pick_snow_image(self):
        p = filedialog.askopenfilename(filetypes=[("Images", "*.jpg *.jpeg *.png *.webp")])
        if p:
            self.snow_image_path = p
            self.snow_img_lbl.configure(text=f"Ready: {Path(p).name}")

    def _pick_live_image(self):
        p = filedialog.askopenfilename(filetypes=[("Images", "*.jpg *.jpeg *.png *.webp")])
        if p:
            self.live_image_path = p
            self.live_img_lbl.configure(text=f"Ready: {Path(p).name}")

    def _pick_live_audio(self):
        p = filedialog.askopenfilename(filetypes=[("Audio", "*.mp3 *.m4a *.wav *.aac *.ogg")])
        if p:
            self.live_audio_path = p
            self.live_audio_lbl.configure(text=f"Local audio: {Path(p).name}")
            self.live_url_entry.delete(0, "end")

    def _set_busy(self, busy: bool, status: str = None, progress: float = None):
        def _apply():
            self.is_busy = busy
            state = "disabled" if busy else "normal"
            for b in (self.dl_btn, self.snow_btn, self.mshorts_btn, self.live_btn):
                b.configure(state=state)
            if busy:
                self.cancel_btn.pack(side="left", padx=(8, 0))
            else:
                self.cancel_btn.pack_forget()
            if status is not None:
                self.status_label.configure(text=status)
            if progress is not None:
                self.progress_bar.set(max(0.0, min(1.0, progress)))
        self.after(0, _apply)

    def _update_ui(self, status: str, progress: float = None):
        def _apply():
            self.status_label.configure(text=status)
            if progress is not None:
                self.progress_bar.set(max(0.0, min(1.0, progress)))
        self.after(0, _apply)

    def cancel_task(self):
        self.cancel_flag = True
        self._update_ui("Cancelling...")
        if self.active_proc is not None:
            try:
                self.active_proc.terminate()
            except Exception:
                pass

    def receive_external_url(self, url: str):
        self.deiconify()
        self.lift()
        self.switch_mode(0)
        self.url_box.delete("1.0", "end")
        self.url_box.insert("1.0", url)
        if not self.is_busy:
            self.start_download()

    def _start_local_bridge(self):
        LocalBridgeHandler.app_ref = self
        def _serve():
            try:
                srv = HTTPServer(("127.0.0.1", 48912), LocalBridgeHandler)
                srv.serve_forever()
            except Exception:
                pass
        threading.Thread(target=_serve, daemon=True).start()

    def _open_menu_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("Menu")
        win.geometry("290x280")
        win.configure(fg_color="#131B2E")
        win.grab_set()

        items = [
            ("Update App (GitHub)", lambda: (win.destroy(), self.check_for_updates(silent=False))),
            ("Open Downloads Folder", lambda: (win.destroy(), os.startfile(str(DOWNLOADS_DIR)) if sys.platform == "win32" else webbrowser.open(str(DOWNLOADS_DIR)))),
            ("Cookies Manager", lambda: (win.destroy(), self._open_cookies_dialog())),
            ("Clear TikTok History", lambda: (DOWNLOADED_IDS_FILE.unlink(missing_ok=True), win.destroy(), messagebox.showinfo("Done", "TikTok download history cleared."))),
        ]
        for label, cmd in items:
            ctk.CTkButton(win, text=label, height=42, corner_radius=12, fg_color="#1F2A44", hover_color="#3B82F6", command=cmd).pack(fill="x", padx=18, pady=7)

    def _open_cookies_dialog(self):
        win = ctk.CTkToplevel(self)
        win.title("Cookies Manager")
        win.geometry("340x280")
        win.configure(fg_color="#131B2E")
        win.grab_set()

        has_c = COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0
        lbl = ctk.CTkLabel(win, text="cookies.txt is Active" if has_c else "No cookies.txt saved yet", font=("Segoe UI", 13, "bold"))
        lbl.pack(pady=(18, 10))

        def imp():
            p = filedialog.askopenfilename(filetypes=[("Text", "*.txt"), ("All", "*.*")])
            if p:
                shutil.copy2(p, COOKIES_FILE)
                messagebox.showinfo("Imported", "cookies.txt imported!")
                win.destroy()

        def exp():
            if not COOKIES_FILE.exists():
                messagebox.showwarning("Empty", "No cookies.txt found.")
                return
            p = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="cookies_backup.txt")
            if p:
                shutil.copy2(COOKIES_FILE, p)
                messagebox.showinfo("Exported", "cookies.txt exported!")

        def clr():
            COOKIES_FILE.unlink(missing_ok=True)
            messagebox.showinfo("Cleared", "Cookies cleared.")
            win.destroy()

        ctk.CTkButton(win, text="Import cookies.txt", height=40, corner_radius=12, command=imp).pack(fill="x", padx=20, pady=6)
        ctk.CTkButton(win, text="Export cookies.txt", height=40, corner_radius=12, command=exp).pack(fill="x", padx=20, pady=6)
        ctk.CTkButton(win, text="Clear Saved Cookies", height=40, corner_radius=12, fg_color="#EF4444", command=clr).pack(fill="x", padx=20, pady=6)

    # ---------------- DOWNLOADER ----------------
    def start_download(self):
        if self.is_busy:
            return
        raw = self.url_box.get("1.0", "end").strip()
        if not raw:
            messagebox.showwarning("Missing URL", "Please enter a video, playlist, or @profile link.")
            return
        quality = self.quality_var.get()
        next30 = self.next30_var.get()
        self.cancel_flag = False
        self._set_busy(True, "Starting...", 0.0)
        threading.Thread(target=self._run_download_worker, args=(raw, quality, next30), daemon=True).start()

    def _run_download_worker(self, raw: str, quality: str, next30: bool):
        temp_dir = Path(tempfile.mkdtemp(prefix="ahmad_dl_"))
        try:
            lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
            is_audio = (quality == "Audio Only (MP3)")

            if len(lines) > 1:
                total = len(lines)
                saved = 0
                for idx, link in enumerate(lines):
                    if self.cancel_flag:
                        raise InterruptedError("Cancelled")
                    label = f"Bulk {idx + 1} / {total}"
                    item_dir = temp_dir / f"b_{idx}"
                    item_dir.mkdir(parents=True, exist_ok=True)
                    f = self._download_single(link, item_dir, quality, is_audio, label)
                    shutil.move(str(f), str(DOWNLOADS_DIR / f.name))
                    saved += 1
                self._set_busy(False, f"Done! Saved {saved} / {total} files.", 1.0)
                return

            url = lines[0]
            is_tiktok = "tiktok.com" in url.lower()
            is_tk_profile = is_tiktok and "/video/" not in url.lower() and "vt.tiktok.com" not in url.lower() and "vm.tiktok.com" not in url.lower() and "/@" in url
            is_yt = ("youtube.com" in url.lower() or "youtu.be" in url.lower())
            is_yt_playlist = is_yt and ("/playlist" in url.lower() or ("list=" in url.lower() and "watch?v=" not in url.lower() and "youtu.be/" not in url.lower()))

            if is_tk_profile:
                self._download_tiktok_profile(url, temp_dir, is_audio)
            elif is_tiktok and next30:
                self._download_tiktok_next30(url, temp_dir, is_audio)
            elif is_yt_playlist:
                self._download_yt_playlist(url, temp_dir, quality, is_audio)
            else:
                f = self._download_single(url, temp_dir, quality, is_audio, "Video 1 / 1")
                shutil.move(str(f), str(DOWNLOADS_DIR / f.name))
                self._set_busy(False, f"Saved: {f.name}", 1.0)
        except InterruptedError:
            self._set_busy(False, "Cancelled.", 0.0)
        except Exception as e:
            self._set_busy(False, f"Error: {e}", 0.0)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _download_single(self, url: str, out_dir: Path, quality: str, is_audio: bool, label: str) -> Path:
        if "tiktok.com" in url.lower():
            try:
                api = f"https://www.tikwm.com/api/?url={urllib.parse.quote(url)}&hd=1"
                r = requests.get(api, headers={"User-Agent": "Mozilla/5.0"}, timeout=12)
                j = r.json()
                if j.get("code") == 0:
                    d = j["data"]
                    m_url = d.get("music") if is_audio else (d.get("hdplay") or d.get("play"))
                    if m_url:
                        ext = "mp3" if is_audio else "mp4"
                        dest = out_dir / f"tiktok_{d.get('id', int(time.time()))}.{ext}"
                        self._download_http_file(m_url, dest, label)
                        return dest
            except Exception:
                pass

        return self._download_with_ytdlp(url, out_dir, quality, label)

    def _download_http_file(self, url: str, dest: Path, label: str):
        with requests.get(url, stream=True, timeout=20, headers={"User-Agent": "Mozilla/5.0"}) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0))
            done = 0
            t0 = time.time()
            with dest.open("wb") as f:
                for chunk in r.iter_content(chunk_size=65536):
                    if self.cancel_flag:
                        raise InterruptedError("Cancelled")
                    if chunk:
                        f.write(chunk)
                        done += len(chunk)
                        if total > 0:
                            pct = done / total
                            spd = (done / max(0.1, time.time() - t0)) / (1024 * 1024)
                            self._update_ui(f"{label} — {int(pct*100)}% ({spd:.1f} MB/s)", pct)

    def _download_with_ytdlp(self, url: str, out_dir: Path, quality: str, label: str) -> Path:
        def hook(d):
            if self.cancel_flag:
                raise InterruptedError("Cancelled")
            if d["status"] == "downloading":
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                dl = d.get("downloaded_bytes") or 0
                pct = (dl / tot) if tot > 0 else 0.0
                spd = (d.get("speed") or 0) / (1024 * 1024)
                self._update_ui(f"{label} — {int(pct*100)}% ({spd:.1f} MB/s)", pct)

        fmt_map = {
            "Fastest (Auto HD)": "22/18/best[ext=mp4]/best",
            "1080p Full HD": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080]/best",
            "720p HD": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]/best",
            "480p": "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480]/best",
            "Best Quality (MP4)": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
        }

        opts = {
            "outtmpl": str(out_dir / "%(title).60s_%(id)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "ffmpeg_location": FFMPEG_EXE,
            "progress_hooks": [hook],
            "concurrent_fragment_downloads": 4,
        }
        if COOKIES_FILE.exists() and COOKIES_FILE.stat().st_size > 0:
            opts["cookiefile"] = str(COOKIES_FILE)

        if quality == "Audio Only (MP3)":
            opts["format"] = "bestaudio/best"
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
        else:
            opts["format"] = fmt_map.get(quality, fmt_map["Best Quality (MP4)"])
            opts["merge_output_format"] = "mp4"

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
        except Exception:
            if self.cancel_flag:
                raise
            opts.pop("format", None)
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])

        files = [p for p in out_dir.iterdir() if p.is_file()]
        if not files:
            raise RuntimeError("No output file produced")
        return files[0]

    def _download_yt_playlist(self, playlist_url: str, temp_dir: Path, quality: str, is_audio: bool):
        self._update_ui("Fetching YouTube playlist...", 0.0)
        with yt_dlp.YoutubeDL({"extract_flat": True, "quiet": True, "ignoreerrors": True}) as ydl:
            info = ydl.extract_info(playlist_url, download=False)
        entries = [e for e in (info.get("entries") or []) if e and e.get("id")]
        if not entries:
            raise RuntimeError("No videos found in playlist")
        total = len(entries)
        saved = 0
        for i, entry in enumerate(entries):
            if self.cancel_flag:
                raise InterruptedError("Cancelled")
            v_url = f"https://www.youtube.com/watch?v={entry['id']}"
            item_dir = temp_dir / f"pl_{i}"
            item_dir.mkdir(parents=True, exist_ok=True)
            try:
                f = self._download_with_ytdlp(v_url, item_dir, quality, f"Playlist {i+1}/{total}")
                shutil.move(str(f), str(DOWNLOADS_DIR / f.name))
                saved += 1
            except InterruptedError:
                raise
            except Exception:
                pass
            finally:
                shutil.rmtree(item_dir, ignore_errors=True)
        self._set_busy(False, f"Playlist: Saved {saved} / {total} videos!", 1.0)

    def _download_tiktok_profile(self, profile_url: str, temp_dir: Path, is_audio: bool):
        m = re.search(r"@([A-Za-z0-9._]+)", profile_url)
        if not m:
            raise ValueError("Invalid TikTok @profile URL")
        username = m.group(1)
        seen = load_downloaded_ids()
        self._update_ui(f"Loading @{username}...", 0.0)
        opts = {
            "outtmpl": str(temp_dir / f"tiktok_{username}_%(id)s.%(ext)s"),
            "playlistend": 30,
            "ignoreerrors": True,
            "quiet": True,
            "ffmpeg_location": FFMPEG_EXE,
            "impersonate": "chrome",
        }
        if is_audio:
            opts["format"] = "bestaudio/best"
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]
        else:
            opts["format"] = "best[ext=mp4]/best"

        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([profile_url])

        saved = 0
        for f in temp_dir.iterdir():
            if f.is_file():
                vid_id = f.stem.split("_")[-1]
                if vid_id not in seen:
                    shutil.move(str(f), str(DOWNLOADS_DIR / f.name))
                    mark_downloaded(vid_id)
                    saved += 1
        self._set_busy(False, f"Profile @{username}: Saved {saved} videos!", 1.0)

    def _download_tiktok_next30(self, video_url: str, temp_dir: Path, is_audio: bool):
        self._update_ui("Scanning creator profile...", 0.0)
        r = requests.get(f"https://www.tikwm.com/api/?url={urllib.parse.quote(video_url)}&hd=1", timeout=12)
        d = r.json()["data"]
        target_id = str(d["id"])
        username = d["author"]["unique_id"]
        collected, found, cursor, has_more = [], False, "0", True
        while has_more and len(collected) < 30:
            if self.cancel_flag:
                raise InterruptedError("Cancelled")
            lr = requests.get(f"https://www.tikwm.com/api/user/posts?unique_id={username}&count=30&cursor={cursor}", timeout=12).json()
            if lr.get("code") != 0:
                break
            ld = lr["data"]
            for it in ld.get("videos", []):
                if not found and str(it.get("video_id")) == target_id:
                    found = True
                if found:
                    collected.append(it)
                    if len(collected) >= 30:
                        break
            has_more = ld.get("hasMore", False)
            cursor = ld.get("cursor", "0")
            if has_more:
                time.sleep(1.1)

        for i, it in enumerate(collected):
            m_url = it.get("music") if is_audio else (it.get("hdplay") or it.get("play"))
            if m_url:
                ext = "mp3" if is_audio else "mp4"
                dest = DOWNLOADS_DIR / f"tiktok_{username}_{it.get('video_id')}.{ext}"
                self._download_http_file(m_url, dest, f"Next 30: {i+1}/{len(collected)}")
        self._set_busy(False, f"Saved {len(collected)} videos from @{username}!", 1.0)

    # ---------------- SNOW VIDEO MAKER ----------------
    def start_snow_video(self):
        if self.is_busy:
            return
        url = self.snow_url_entry.get().strip()
        if not url:
            messagebox.showwarning("Missing Song", "Please paste a song link.")
            return
        if not self.snow_image_path or not Path(self.snow_image_path).exists():
            messagebox.showwarning("Missing Image", "Please select a thumbnail image.")
            return
        self.cancel_flag = False
        self._set_busy(True, "Downloading song audio...", 0.0)
        threading.Thread(target=self._run_snow_worker, args=(url, self.snow_image_path), daemon=True).start()

    def _run_snow_worker(self, url: str, img_path: str):
        temp_dir = Path(tempfile.mkdtemp(prefix="ahmad_snow_"))
        try:
            audio_file = self._download_with_ytdlp(url, temp_dir, "Audio Only (MP3)", "Song Audio")
            duration = get_audio_duration(str(audio_file))
            out_file = DOWNLOADS_DIR / f"SnowVideo_{int(time.time())}.mp4"
            self._render_or_stream_snow(img_path, str(audio_file), duration, str(out_file), is_live=False)
            self._set_busy(False, f"Saved 720p Snow Video: {out_file.name}", 1.0)
        except InterruptedError:
            self._set_busy(False, "Snow export cancelled.", 0.0)
        except Exception as e:
            self._set_busy(False, f"Error: {e}", 0.0)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _render_or_stream_snow(self, img_path: str, audio_path: str, duration: float, target: str, is_live: bool):
        w, h, fps = 1280, 720, 24
        bg = center_crop_720p(img_path, w, h)
        total_frames = max(fps, int(duration * fps))

        cmd = [FFMPEG_EXE, "-y"]
        if is_live:
            cmd += ["-re"]
        cmd += [
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
            "-i", audio_path,
            "-c:v", "libx264", "-preset", "veryfast", "-b:v", "2500k", "-g", "48", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-shortest",
        ]
        if is_live:
            cmd += ["-f", "flv", target]
        else:
            cmd += [target]

        self.active_proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW
        )

        flakes = [
            [random.uniform(0, w), random.uniform(0, h), random.uniform(1.8, 5.5), random.uniform(2.0, 5.5), random.uniform(0.5, 1.5), random.uniform(0, 6.28)]
            for _ in range(110)
        ]

        t0 = time.time()
        try:
            for f_idx in range(total_frames):
                if self.cancel_flag or self.active_proc.poll() is not None:
                    break
                frame = bg.copy()
                draw = ImageDraw.Draw(frame)
                t_sec = f_idx / fps
                for fl in flakes:
                    fl[1] += fl[3]
                    fl[0] += math.sin(t_sec * 2.0 + fl[5]) * fl[4]
                    if fl[1] > h + 8:
                        fl[1] = -8
                        fl[0] = random.uniform(0, w)
                    r = fl[2]
                    draw.ellipse((fl[0] - r, fl[1] - r, fl[0] + r, fl[1] + r), fill=(245, 248, 255))
                self.active_proc.stdin.write(frame.tobytes())
                if f_idx % 24 == 0:
                    pct = f_idx / total_frames
                    if is_live:
                        el = int(time.time() - t0)
                        self._update_ui(f"LIVE {el//60:02d}:{el%60:02d} / {int(duration)//60:02d}:{int(duration)%60:02d}", pct)
                    else:
                        self._update_ui(f"Rendering 720p Snow Video — {int(pct*100)}%", pct)
            self.active_proc.stdin.close()
            self.active_proc.wait()
            if self.cancel_flag:
                raise InterruptedError("Cancelled")
            if self.active_proc.returncode not in (0, None):
                err = self.active_proc.stderr.read().decode(errors="ignore")[-250:]
                raise RuntimeError(f"FFmpeg failed: {err}")
        finally:
            self.active_proc = None

    # ---------------- M SHORTS ----------------
    def start_mshorts(self):
        if self.is_busy:
            return
        url = self.mshorts_entry.get().strip()
        if not url:
            messagebox.showwarning("Missing URL", "Please paste a YouTube Shorts link.")
            return
        style = self.mshorts_style_var.get()
        mute = self.mshorts_mute_var.get()
        self.cancel_flag = False
        self._set_busy(True, "Downloading Shorts...", 0.0)
        threading.Thread(target=self._run_mshorts_worker, args=(url, style, mute), daemon=True).start()

    def _run_mshorts_worker(self, url: str, style: str, mute: bool):
        temp_dir = Path(tempfile.mkdtemp(prefix="ahmad_mshorts_"))
        try:
            raw_file = self._download_with_ytdlp(url, temp_dir, "Best Quality (MP4)", "M Shorts")
            self._update_ui("Applying color & hue effect...", 0.6)
            out_file = DOWNLOADS_DIR / f"MShorts_{int(time.time())}.mp4"
            vf_map = {
                "Hue Shift + Vibrant": "hue=h=25:s=1.35,eq=contrast=1.12:brightness=0.02",
                "Cool Blue Tone": "hue=h=-35:s=1.2,eq=contrast=1.08",
                "Warm Golden Tone": "hue=h=15:s=1.3,eq=contrast=1.1:brightness=0.03",
                "Mirror + Color Shift": "hflip,hue=h=20:s=1.28,eq=contrast=1.1",
            }
            vf = vf_map.get(style, "hue=h=25:s=1.3")
            cmd = [FFMPEG_EXE, "-y", "-i", str(raw_file), "-vf", vf, "-c:v", "libx264", "-preset", "veryfast"]
            cmd += ["-an"] if mute else ["-c:a", "copy"]
            cmd.append(str(out_file))
            proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
            if proc.returncode != 0:
                raise RuntimeError("Color processing failed")
            self._set_busy(False, f"Saved M Shorts: {out_file.name}", 1.0)
        except InterruptedError:
            self._set_busy(False, "M Shorts cancelled.", 0.0)
        except Exception as e:
            self._set_busy(False, f"Error: {e}", 0.0)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    # ---------------- YT LIVE ----------------
    def start_yt_live(self):
        if self.is_busy:
            return
        key = self.live_key_entry.get().strip()
        if not key:
            messagebox.showwarning("Missing Key", "Please paste your YouTube Stream Key.")
            return
        self.config_data["yt_live_key"] = key
        save_config(self.config_data)

        url = self.live_url_entry.get().strip()
        if not url and (not self.live_audio_path or not Path(self.live_audio_path).exists()):
            messagebox.showwarning("Missing Audio", "Paste a song link or pick a local audio file.")
            return
        if not self.live_image_path or not Path(self.live_image_path).exists():
            messagebox.showwarning("Missing Thumbnail", "Please select a thumbnail image.")
            return

        self.cancel_flag = False
        self._set_busy(True, "Preparing YT Live stream...", 0.0)
        threading.Thread(target=self._run_ytlive_worker, args=(key, url, self.live_audio_path, self.live_image_path), daemon=True).start()

    def _run_ytlive_worker(self, key: str, url: str, local_audio: str, img_path: str):
        temp_dir = Path(tempfile.mkdtemp(prefix="ahmad_live_"))
        try:
            audio_path = local_audio if not url else str(self._download_with_ytdlp(url, temp_dir, "Audio Only (MP3)", "Live Audio"))
            duration = get_audio_duration(audio_path)
            self._update_ui("Connecting to YouTube Live...", 0.1)
            self._render_or_stream_snow(img_path, audio_path, duration, f"rtmp://a.rtmp.youtube.com/live2/{key}", is_live=True)
            self._set_busy(False, "YT Live stream ended.", 1.0)
        except InterruptedError:
            self._set_busy(False, "YT Live stopped.", 0.0)
        except Exception as e:
            self._set_busy(False, f"Live Error: {e}", 0.0)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    # ---------------- GITHUB SELF-UPDATER ----------------
    def check_for_updates(self, silent: bool = False):
        if not silent:
            self._update_ui("Checking GitHub for updates...")
        def _worker():
            try:
                r = requests.get(GITHUB_RELEASE_PAGE, timeout=12, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code == 404:
                    if not silent:
                        self.after(0, lambda: messagebox.showinfo("Updates", "No GitHub Release published yet."))
                    return
                r.raise_for_status()
                m = re.search(r"versionCode=(\d+)", r.text) or re.search(r"v1\.0\.(\d+)", r.text)
                remote_code = int(m.group(1)) if m else 0
                self.after(0, lambda: self._handle_update_result(remote_code, silent))
            except Exception as e:
                if not silent:
                    self.after(0, lambda err=e: messagebox.showerror("Update Error", f"Check failed: {err}"))
        threading.Thread(target=_worker, daemon=True).start()

    def _handle_update_result(self, remote_code: int, silent: bool):
        if remote_code > APP_VERSION_CODE:
            self._update_ui(f"Update ready: Build #{remote_code} (current #{APP_VERSION_CODE})")
            if messagebox.askyesno("Update Available", f"New Build #{remote_code} is ready on GitHub! Download & install now?"):
                self._download_and_install_exe()
        elif not silent:
            self._update_ui(f"Up to date (Build #{APP_VERSION_CODE})")
            if messagebox.askyesno("Up to Date", f"You are on Build #{APP_VERSION_CODE} (latest: #{remote_code}). Reinstall anyway?"):
                self._download_and_install_exe()

    def _download_and_install_exe(self):
        if not getattr(sys, "frozen", False):
            messagebox.showinfo("Dev Mode", "Self-update replaces the compiled .exe when running the built AhmadDownloader.exe.")
            return
        self._set_busy(True, "Downloading update...", 0.0)
        def _dl():
            try:
                cur_exe = Path(sys.executable)
                new_exe = cur_exe.with_name("AhmadDownloader_new.exe")
                self._download_http_file(GITHUB_EXE_URL, new_exe, "Updating App")
                bat = cur_exe.with_name("update_app.bat")
                bat.write_text(
                    f'@echo off\r\ntimeout /t 2 /nobreak >nul\r\nmove /y "{new_exe}" "{cur_exe}"\r\nstart "" "{cur_exe}"\r\ndel "%~f0"\r\n',
                    encoding="utf-8"
                )
                subprocess.Popen(["cmd", "/c", str(bat)], creationflags=CREATE_NO_WINDOW)
                self.after(0, self.destroy)
            except Exception as e:
                self._set_busy(False, f"Update failed: {e}", 0.0)
        threading.Thread(target=_dl, daemon=True).start()


if __name__ == "__main__":
    app = AhmadDownloaderApp()
    app.mainloop()
