# -*- coding: utf-8 -*-
"""
REC — grabador de pantalla sencillo, minimalista y eficaz (Windows 10/11)

  · Graba pantalla completa (una o todas), una ventana o un área seleccionada
  · Con o sin sonido del sistema y/o micrófono
  · Capturas de pantalla (PNG / JPG)
  · Calidad, FPS, resolución, formato (MP4 / MKV / GIF) y codificador por GPU
  · Atajos globales: Ctrl+Alt+R grabar/detener · Ctrl+Alt+S captura

Requisitos: Python 3.8+, ffmpeg y (para sonido) el paquete pyaudiowpatch.
Ejecuta instalar.bat una vez y listo.
"""
import ctypes
import glob
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from ctypes import wintypes
from datetime import datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:
    import pyaudiowpatch as pyaudio
except Exception:  # sin sonido si no está instalado
    pyaudio = None

APP_NAME = "REC"
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_CONSOLE = 0x00000010

# ---------------------------------------------------------------- estilo
BG = "#F5F5F7"
CARD = "#FFFFFF"
TEXT = "#1D1D1F"
MUTED = "#86868B"
BORDER = "#DADADF"
SOFT = "#E9E9EE"
SOFT_H = "#DDDDE3"
ACCENT = "#F0192E"
ACCENT_H = "#C8102A"
DARK = "#1D1D1F"
DARK_H = "#3A3A3C"
LINK = "#0A66FF"
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI Semibold", 10)
FONT_S = ("Segoe UI", 9)

QUALITY = {"Máxima": 16, "Alta": 20, "Media": 24, "Ligera": 29}
RESOLUTIONS = {"Original": None, "1440p": 1440, "1080p": 1080, "720p": 720, "480p": 480}
CPU_PRESETS = {"Rápida (menos CPU)": "ultrafast", "Equilibrada": "veryfast",
               "Mejor compresión": "faster"}
ENCODER_NAMES = {"auto": "Automático (GPU si hay)", "libx264": "CPU · x264",
                 "h264_nvenc": "NVIDIA NVENC", "h264_qsv": "Intel Quick Sync",
                 "h264_amf": "AMD AMF"}
HW_ORDER = ["h264_nvenc", "h264_qsv", "h264_amf"]

_APPDATA = os.environ.get("APPDATA", os.path.expanduser("~"))
CONFIG_DIR = os.path.join(_APPDATA, "REC")
OLD_CONFIG = os.path.join(_APPDATA, "GrabadorPantalla", "config.json")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
ERROR_LOG = os.path.join(CONFIG_DIR, "ultimo_error.txt")

DEFAULTS = {
    "folder": os.path.join(os.path.expanduser("~"), "Videos", "REC"),
    "mode": "screen", "monitor": 1, "area": None,
    "quality": "Alta", "fps": 30, "resolution": "Original", "fmt": "mp4",
    "encoder": "auto", "cpu_preset": "Equilibrada",
    "cursor": True, "shot_cursor": False, "shot_fmt": "png",
    "countdown": 3, "minimize": True, "floating_bar": True,
    "sys_audio": True, "mic_audio": False, "mic_device": "Predeterminado",
    "audio_offset_ms": 0,
    "ffmpeg_path": "", "hw_encoders": None, "hw_for": "",
}


def load_config():
    cfg = dict(DEFAULTS)
    path = CONFIG_PATH if os.path.isfile(CONFIG_PATH) else OLD_CONFIG  # migra la config antigua
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def log_error(text):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(ERROR_LOG, "w", encoding="utf-8") as f:
            f.write(datetime.now().isoformat() + "\n" + text)
    except Exception:
        pass


# ---------------------------------------------------------------- Win32
user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi


def _setup_win32():
    H = wintypes.HWND
    sigs = {
        "IsWindowVisible": [H], "GetWindowTextLengthW": [H],
        "GetWindowTextW": [H, wintypes.LPWSTR, ctypes.c_int],
        "GetWindowLongW": [H, ctypes.c_int],
        "GetWindowThreadProcessId": [H, ctypes.POINTER(wintypes.DWORD)],
        "IsIconic": [H], "IsWindow": [H], "ShowWindow": [H, ctypes.c_int],
        "SetForegroundWindow": [H], "BringWindowToTop": [H],
        "GetWindowRect": [H, ctypes.POINTER(wintypes.RECT)],
        "GetAncestor": [H, wintypes.UINT],
    }
    for name, args in sigs.items():
        getattr(user32, name).argtypes = args
    user32.GetAncestor.restype = H
    try:
        user32.SetWindowDisplayAffinity.argtypes = [H, wintypes.DWORD]
    except Exception:
        pass
    dwmapi.DwmGetWindowAttribute.argtypes = [H, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]


def set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def virtual_screen():
    return (user32.GetSystemMetrics(76), user32.GetSystemMetrics(77),
            user32.GetSystemMetrics(78), user32.GetSystemMetrics(79))


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def list_monitors():
    mons = []
    proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def cb(hmon, hdc, lprc, lparam):
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        r = mi.rcMonitor
        mons.append((r.left, r.top, r.right - r.left, r.bottom - r.top, bool(mi.dwFlags & 1)))
        return 1

    proc = proc_t(cb)
    user32.EnumDisplayMonitors(None, None, proc, 0)
    mons.sort(key=lambda m: (not m[4], m[0], m[1]))  # principal primero
    return mons


def list_windows():
    res = []
    me = os.getpid()
    proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            n = user32.GetWindowTextLengthW(hwnd)
            if n == 0:
                return True
            if user32.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW
                return True
            cloaked = wintypes.DWORD(0)
            dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            if cloaked.value:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == me:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value == "Program Manager":
                return True
            res.append((hwnd, buf.value))
        except Exception:
            pass
        return True

    proc = proc_t(cb)
    user32.EnumWindows(proc, 0)
    return res


def window_rect(hwnd):
    r = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def focus_window(hwnd):
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.keybd_event(0x12, 0, 0, 0)  # ALT: desbloquea SetForegroundWindow
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        user32.keybd_event(0x12, 0, 2, 0)
    except Exception:
        pass


def exclude_from_capture(win):
    """Oculta una ventana propia en las grabaciones (Windows 10 2004+)."""
    try:
        win.update_idletasks()
        hwnd = user32.GetAncestor(win.winfo_id(), 2)
        user32.SetWindowDisplayAffinity(hwnd, 0x11)  # WDA_EXCLUDEFROMCAPTURE
    except Exception:
        pass


def norm_region(x, y, w, h, even=True):
    vx, vy, vw, vh = virtual_screen()
    x2, y2 = min(x + w, vx + vw), min(y + h, vy + vh)
    x, y = max(x, vx), max(y, vy)
    w, h = x2 - x, y2 - y
    if even:
        w -= w % 2
        h -= h % 2
    return int(x), int(y), int(w), int(h)


# ---------------------------------------------------------------- ffmpeg
def app_dir():
    return os.path.dirname(os.path.abspath(sys.argv[0] if sys.argv and sys.argv[0] else __file__))


def find_ffmpeg():
    la = os.environ.get("LOCALAPPDATA", "")
    here = app_dir()
    cands = [os.path.join(here, "ffmpeg.exe"), os.path.join(here, "ffmpeg", "bin", "ffmpeg.exe"),
             shutil.which("ffmpeg") or "",
             os.path.join(la, "Microsoft", "WinGet", "Links", "ffmpeg.exe")]
    cands += sorted(glob.glob(os.path.join(la, "Microsoft", "WinGet", "Packages", "*FFmpeg*",
                                           "*", "bin", "ffmpeg.exe")), reverse=True)
    cands += [r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
              r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
              os.path.expanduser(r"~\scoop\shims\ffmpeg.exe")]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return ""


def run_hidden(args, timeout=None):
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)


def probe_hw_encoders(ff):
    found = []
    for enc in HW_ORDER:
        args = [ff, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                "-i", "color=black:s=640x360:r=30:d=0.3"]
        args += ["-vf", "format=nv12" if enc == "h264_qsv" else "format=yuv420p"]
        args += ["-c:v", enc, "-f", "null", "-"]
        try:
            if run_hidden(args, timeout=20).returncode == 0:
                found.append(enc)
        except Exception:
            pass
    return found


N_VARIANTS = 4


def capture_input(region, fps, cursor, variant):
    """Distintas formas de abrir gdigrab, de la más completa a la más simple.
    Algunas compilaciones de ffmpeg rechazan ciertas opciones de entrada; en ese
    caso se captura el escritorio entero y se recorta con un filtro."""
    x, y, w, h = region
    if variant <= 1:
        inp = (["-thread_queue_size", "1024"] if variant == 0 else []) + [
            "-f", "gdigrab", "-framerate", str(fps), "-draw_mouse", "1" if cursor else "0",
            "-offset_x", str(x), "-offset_y", str(y), "-video_size", f"{w}x{h}", "-i", "desktop"]
        return inp, []
    vx, vy, _, _ = virtual_screen()
    inp = ["-f", "gdigrab"] + (["-framerate", str(fps)] if variant == 2 else []) + ["-i", "desktop"]
    return inp, [f"crop={w}:{h}:{x - vx}:{y - vy}"]


def build_video_cmd(ff, cfg, region, out, encoder, variant=0):
    x, y, w, h = region
    fps = int(cfg["fps"])
    q = QUALITY.get(cfg["quality"], 20)
    inp, vf = capture_input(region, fps, cfg["cursor"], variant)
    cmd = [ff, "-hide_banner", "-loglevel", "info", "-y"] + inp
    target = RESOLUTIONS.get(cfg["resolution"])
    if target and h > target:
        vf.append(f"scale=-2:{target}:flags=bicubic")
    if encoder == "h264_qsv":
        vf.append("format=nv12")
        enc = ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", str(q)]
    elif encoder == "h264_nvenc":
        vf.append("format=yuv420p")
        enc = ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", str(q), "-b:v", "0"]
    elif encoder == "h264_amf":
        vf.append("format=yuv420p")
        enc = ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp",
               "-qp_i", str(q), "-qp_p", str(q)]
    else:
        vf.append("format=yuv420p")
        enc = ["-c:v", "libx264", "-preset", CPU_PRESETS.get(cfg["cpu_preset"], "veryfast"),
               "-crf", str(q)]
    return cmd + ["-vf", ",".join(vf)] + enc + ["-g", str(fps * 2), "-r", str(fps), out]


def build_shot_cmd(ff, region, path, cursor, variant=0):
    inp, vf = capture_input(region, 30, cursor, variant)
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y"] + inp
    if vf:
        cmd += ["-vf", ",".join(vf)]
    cmd += ["-frames:v", "1"]
    if path.lower().endswith((".jpg", ".jpeg")):
        cmd += ["-q:v", "2"]
    return cmd + [path]


def build_final_cmd(ff, video, tracks, v_t0, out, fmt, offset_ms, fps):
    """tracks: lista de (ruta_wav, t0_epoch)."""
    if fmt == "gif":
        fc = (f"fps={min(int(fps), 15)},scale='min(960,iw)':-1:flags=lanczos,split[a][b];"
              "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5"
              ":diff_mode=rectangle")
        return [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", video,
                "-filter_complex", fc, out]
    cmd = [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", video]
    chains, labels = [], []
    for i, (path, t0) in enumerate(tracks, 1):
        cmd += ["-i", path]
        off = (t0 - v_t0) + offset_ms / 1000.0
        ch = f"[{i}:a]aresample=48000"
        if off > 0.01:
            ch += f",adelay=delays={int(round(off * 1000))}:all=1"
        elif off < -0.01:
            ch += f",atrim=start={-off:.3f},asetpts=PTS-STARTPTS"
        ch += ",aformat=sample_fmts=fltp:channel_layouts=stereo"
        lab = "[aout]" if len(tracks) == 1 else f"[a{i}]"
        chains.append(ch + lab)
        labels.append(lab)
    cmd += ["-map", "0:v"]
    if tracks:
        if len(tracks) > 1:
            chains.append("".join(labels) + f"amix=inputs={len(tracks)}:duration=longest"
                          ":dropout_transition=0:normalize=0[aout]")
        cmd += ["-filter_complex", ";".join(chains), "-map", "[aout]",
                "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += ["-c:v", "copy"]
    if fmt == "mp4":
        cmd += ["-movflags", "+faststart"]
    return cmd + [out]


class VideoRecorder:
    def __init__(self, ff, cfg, region, out, encoder, variant=0):
        self.ff, self.cfg, self.region, self.out, self.encoder = ff, cfg, region, out, encoder
        self.variant = variant
        self.lines = []
        self.start_epoch = None
        self.t_input = None
        self.t_launch = 0
        self.proc = None

    def start(self):
        self.t_launch = time.time()
        self.cmd = build_video_cmd(self.ff, self.cfg, self.region, self.out, self.encoder, self.variant)
        self.proc = subprocess.Popen(
            self.cmd,
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        buf = b""
        fd = self.proc.stderr.fileno()
        while True:
            try:
                chunk = os.read(fd, 4096)
            except Exception:
                break
            if not chunk:
                break
            buf += chunk
            parts = re.split(rb"[\r\n]+", buf)
            buf = parts.pop()
            for p in parts:
                self._line(p.decode("utf-8", "replace"))

    def _line(self, s):
        self.lines.append(s)
        if len(self.lines) > 300:
            del self.lines[:150]
        if self.t_input is None and s.startswith("Input #0"):
            self.t_input = time.time()
        if self.start_epoch is None:
            m = re.search(r"start:\s*([\d.]+)", s)
            if m:
                v = float(m.group(1))
                if abs(v - time.time()) < 120:  # gdigrab marca con hora real
                    self.start_epoch = v

    def video_t0(self):
        if self.start_epoch:
            return self.start_epoch
        if self.t_input:
            return self.t_input - 0.15
        return self.t_launch + 0.4

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.alive():
            try:
                self.proc.stdin.write(b"q")
                self.proc.stdin.flush()
            except Exception:
                pass
            try:
                self.proc.wait(timeout=25)
            except Exception:
                self.proc.kill()
                self.proc.wait()

    def tail(self, n=10):
        return "\n".join([l for l in self.lines if not l.startswith("frame=")][-n:])

    def report(self):
        return ("Orden:\n" + subprocess.list2cmdline(self.cmd) + "\n\nSalida de ffmpeg:\n"
                + self.tail(60))

    def errors(self, n=3):
        keys = ("rror", "Option", "ption ", "Failed", "nvalid", "not found", "Unknown", "Cannot")
        errs = [l for l in self.lines if any(k in l for k in keys)]
        return "\n".join(errs[-n:]) or self.tail(2)

    def input_failed(self):
        return any("input" in l and ("Error" in l or "rror opening" in l) for l in self.lines)


# ---------------------------------------------------------------- audio
class AudioTrack:
    def __init__(self, pa, dev, path, max_ch=None):
        self.pa, self.dev, self.path = pa, dev, path
        ch = int(dev["maxInputChannels"]) or 2
        self.channels = min(ch, max_ch) if max_ch else ch
        self.rate = int(dev["defaultSampleRate"])
        self.t0 = None
        self.frames = 0
        self.q = queue.Queue()
        self.running = False
        self.stream = None
        self.wf = None
        self.th = None

    def _cb(self, data, frame_count, time_info, status):
        if self.t0 is None:
            self.t0 = time.time() - frame_count / float(self.rate)
        self.q.put(data)
        return (None, pyaudio.paContinue)

    def start(self):
        self.wf = wave.open(self.path, "wb")
        self.wf.setnchannels(self.channels)
        self.wf.setsampwidth(2)
        self.wf.setframerate(self.rate)
        self.stream = self.pa.open(format=pyaudio.paInt16, channels=self.channels, rate=self.rate,
                                   input=True, input_device_index=self.dev["index"],
                                   frames_per_buffer=1024, stream_callback=self._cb)
        self.running = True
        self.th = threading.Thread(target=self._writer, daemon=True)
        self.th.start()

    def _writer(self):
        bpf = 2 * self.channels
        while self.running or not self.q.empty():
            try:
                d = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            self.wf.writeframes(d)
            self.frames += len(d) // bpf

    def stop(self):
        try:
            self.stream.stop_stream()
            self.stream.close()
        except Exception:
            pass
        self.running = False
        if self.th:
            self.th.join(timeout=5)
        try:
            self.wf.close()
        except Exception:
            pass

    def valid(self):
        return self.t0 is not None and self.frames > self.rate * 0.2


class AudioSession:
    """Sonido del sistema (WASAPI loopback) y micrófono, cada uno a su WAV."""

    def __init__(self, want_sys, want_mic, mic_name, tmpdir, stamp):
        self.pa = pyaudio.PyAudio()
        self.tracks = []
        self.errors = []
        self.silence = None
        self._spk = None
        wasapi = self.pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        if want_sys:
            try:
                spk = self.pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
                lb = spk if spk.get("isLoopbackDevice") else None
                if lb is None:
                    for d in self.pa.get_loopback_device_info_generator():
                        if spk["name"] in d["name"]:
                            lb = d
                            break
                if lb is None:
                    raise RuntimeError("no se encontró la salida de audio")
                self._spk = spk
                self.tracks.append(AudioTrack(self.pa, lb, os.path.join(tmpdir, f"s_{stamp}.wav")))
            except Exception as e:
                self.errors.append(f"sonido del sistema ({e})")
        if want_mic:
            try:
                dev = None
                if mic_name and mic_name != "Predeterminado":
                    for i in range(self.pa.get_device_count()):
                        d = self.pa.get_device_info_by_index(i)
                        if (d["hostApi"] == wasapi["index"] and d["maxInputChannels"] > 0
                                and not d.get("isLoopbackDevice") and d["name"] == mic_name):
                            dev = d
                            break
                if dev is None:
                    dev = self.pa.get_device_info_by_index(wasapi["defaultInputDevice"])
                self.tracks.append(AudioTrack(self.pa, dev, os.path.join(tmpdir, f"m_{stamp}.wav"),
                                              max_ch=2))
            except Exception as e:
                self.errors.append(f"micrófono ({e})")

    def start(self):
        # Reproduce silencio para que el loopback no se detenga cuando no suena nada
        if self._spk is not None:
            try:
                ch = int(self._spk["maxOutputChannels"]) or 2
                self.silence = self.pa.open(
                    format=pyaudio.paInt16, channels=ch, rate=int(self._spk["defaultSampleRate"]),
                    output=True, output_device_index=self._spk["index"], frames_per_buffer=1024,
                    stream_callback=lambda i, n, t, s: (b"\x00" * (n * ch * 2), pyaudio.paContinue))
            except Exception:
                self.silence = None
        for t in list(self.tracks):
            try:
                t.start()
            except Exception as e:
                self.errors.append(f"{os.path.basename(t.path)} ({e})")
                self.tracks.remove(t)

    def stop(self):
        for t in self.tracks:
            t.stop()
        try:
            if self.silence:
                self.silence.stop_stream()
                self.silence.close()
        except Exception:
            pass
        try:
            self.pa.terminate()
        except Exception:
            pass


def list_mics():
    names = ["Predeterminado"]
    if not pyaudio:
        return names
    try:
        pa = pyaudio.PyAudio()
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        for i in range(pa.get_device_count()):
            d = pa.get_device_info_by_index(i)
            if (d["hostApi"] == wasapi["index"] and d["maxInputChannels"] > 0
                    and not d.get("isLoopbackDevice")):
                names.append(d["name"])
        pa.terminate()
    except Exception:
        pass
    return names


# ---------------------------------------------------------------- widgets
class FlatButton(tk.Label):
    def __init__(self, master, text, command, bg=SOFT, hover=SOFT_H, fg=TEXT, font=FONT,
                 padx=12, pady=6, **kw):
        super().__init__(master, text=text, bg=bg, fg=fg, font=font, padx=padx, pady=pady,
                         cursor="hand2", **kw)
        self._bg, self._hover, self._fg = bg, hover, fg
        self.command = command
        self.enabled = True
        self.bind("<Enter>", lambda e: self.enabled and self.config(bg=self._hover))
        self.bind("<Leave>", lambda e: self.config(bg=self._bg))
        self.bind("<ButtonRelease-1>", self._click)

    def _click(self, e):
        if self.enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self.command()

    def restyle(self, text=None, bg=None, hover=None, fg=None):
        if bg:
            self._bg = bg
        if hover:
            self._hover = hover
        if fg:
            self._fg = fg
        self.config(bg=self._bg, fg=self._fg if self.enabled else MUTED)
        if text is not None:
            self.config(text=text)

    def set_enabled(self, on):
        self.enabled = on
        self.config(fg=self._fg if on else "#B8B8BD", cursor="hand2" if on else "arrow")


class Segmented(tk.Frame):
    def __init__(self, master, options, value, command, s):
        super().__init__(master, bg=SOFT, padx=int(3 * s), pady=int(3 * s))
        self.btns = {}
        self.command = command
        for i, (val, txt) in enumerate(options):
            b = tk.Label(self, text=txt, font=FONT, bg=SOFT, fg=MUTED, pady=int(6 * s),
                         cursor="hand2")
            b.grid(row=0, column=i, sticky="nsew", padx=1)
            self.columnconfigure(i, weight=1, uniform="seg")
            b.bind("<Button-1>", lambda e, v=val: self.select(v, True))
            self.btns[val] = b
        self.select(value, False)

    def select(self, v, fire):
        for k, b in self.btns.items():
            on = k == v
            b.config(bg=CARD if on else SOFT, fg=TEXT if on else MUTED, font=FONT_B if on else FONT)
        if fire:
            self.command(v)


class AreaSelector:
    def __init__(self, root, done):
        self.done = done
        vx, vy, vw, vh = virtual_screen()
        self.vx, self.vy = vx, vy
        t = self.top = tk.Toplevel(root)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.geometry(f"{vw}x{vh}+{vx}+{vy}")
        t.attributes("-alpha", 0.40)
        c = self.c = tk.Canvas(t, bg="black", highlightthickness=0, cursor="crosshair")
        c.pack(fill="both", expand=True)
        pw, ph = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        self.hint = c.create_text(-vx + pw // 2, -vy + ph // 2, fill="white",
                                  font=("Segoe UI Semibold", 18),
                                  text="Arrastra para seleccionar el área   ·   Esc para cancelar")
        self.rect = self.lbl = self.p0 = None
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        c.bind("<Button-3>", lambda e: self._finish(None))
        t.bind("<Escape>", lambda e: self._finish(None))
        t.after(50, lambda: (t.focus_force(), t.grab_set()))

    def _press(self, e):
        self.p0 = (e.x, e.y)
        self.c.delete(self.hint)

    def _drag(self, e):
        if not self.p0:
            return
        x0, y0 = self.p0
        if self.rect is None:
            self.rect = self.c.create_rectangle(x0, y0, e.x, e.y, outline="white", width=2,
                                                fill="#6E6E6E")
            self.lbl = self.c.create_text(0, 0, fill="white", font=("Segoe UI Semibold", 12),
                                          anchor="sw")
        self.c.coords(self.rect, x0, y0, e.x, e.y)
        self.c.coords(self.lbl, min(x0, e.x) + 4, min(y0, e.y) - 6)
        self.c.itemconfig(self.lbl, text=f"{abs(e.x - x0)} × {abs(e.y - y0)}")

    def _release(self, e):
        if not self.p0:
            return
        x0, y0 = self.p0
        x, y = min(x0, e.x), min(y0, e.y)
        w, h = abs(e.x - x0), abs(e.y - y0)
        self._finish(None if (w < 12 or h < 12) else (x + self.vx, y + self.vy, w, h))

    def _finish(self, region):
        try:
            self.top.grab_release()
        except Exception:
            pass
        self.top.destroy()
        self.done(region)


class Countdown:
    def __init__(self, root, n, center, done, cancel, s):
        self.n, self.done, self.cancel_cb = n, done, cancel
        size = int(150 * s)
        t = self.top = tk.Toplevel(root)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.attributes("-alpha", 0.9)
        t.configure(bg=DARK)
        t.geometry(f"{size}x{size}+{int(center[0] - size / 2)}+{int(center[1] - size / 2)}")
        self.lbl = tk.Label(t, text=str(n), fg="white", bg=DARK, font=("Segoe UI Semibold", 44))
        self.lbl.pack(expand=True, fill="both")
        tk.Label(t, text="Esc para cancelar", fg="#A1A1A6", bg=DARK, font=FONT_S).pack(pady=(0, 10))
        t.bind("<Escape>", lambda e: self._stop(True))
        exclude_from_capture(t)
        t.focus_force()
        self.job = t.after(1000, self._tick)

    def _tick(self):
        self.n -= 1
        if self.n <= 0:
            self._stop(False)
        else:
            self.lbl.config(text=str(self.n))
            self.job = self.top.after(1000, self._tick)

    def _stop(self, cancelled):
        try:
            self.top.after_cancel(self.job)
        except Exception:
            pass
        self.top.destroy()
        if cancelled:
            self.cancel_cb()
        else:
            self.top.master.after(150, self.done)


class FloatBar:
    def __init__(self, app):
        s = app.s
        t = self.top = tk.Toplevel(app.root)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg=DARK)
        f = tk.Frame(t, bg=DARK, padx=int(10 * s), pady=int(6 * s))
        f.pack()
        self.dot = tk.Label(f, text="●", fg=ACCENT, bg=DARK, font=("Segoe UI", 11))
        self.dot.pack(side="left")
        self.time = tk.Label(f, text="00:00", fg="white", bg=DARK, font=("Segoe UI Semibold", 11),
                             width=6)
        self.time.pack(side="left", padx=(int(4 * s), int(8 * s)))
        FlatButton(f, "Captura", app.take_screenshot, bg=DARK, hover=DARK_H, fg="white",
                   font=FONT_S, padx=int(8 * s), pady=int(4 * s)).pack(side="left", padx=(0, int(6 * s)))
        FlatButton(f, "■  Detener", app.stop_record, bg=ACCENT, hover=ACCENT_H, fg="white",
                   font=FONT_B, padx=int(10 * s), pady=int(4 * s)).pack(side="left")
        for w in (f, self.dot, self.time):
            w.bind("<ButtonPress-1>", self._start_move)
            w.bind("<B1-Motion>", self._move)
        t.update_idletasks()
        pw = user32.GetSystemMetrics(0)
        t.geometry(f"+{(pw - t.winfo_width()) // 2}+{int(10 * s)}")
        exclude_from_capture(t)
        self._blink = True

    def _start_move(self, e):
        self._off = (e.x_root - self.top.winfo_x(), e.y_root - self.top.winfo_y())

    def _move(self, e):
        self.top.geometry(f"+{e.x_root - self._off[0]}+{e.y_root - self._off[1]}")

    def tick(self, text):
        self.time.config(text=text)
        self._blink = not self._blink
        self.dot.config(fg=ACCENT if self._blink else DARK)

    def destroy(self):
        try:
            self.top.destroy()
        except Exception:
            pass


def fmt_time(sec):
    sec = int(sec)
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


# ---------------------------------------------------------------- app
class App:
    def __init__(self, root):
        self.root = root
        self.s = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.cfg = load_config()
        self.uiq = queue.Queue()
        self.state = "idle"  # idle · starting · recording · saving
        self.rec = None
        self.audio = None
        self.float_bar = None
        self.session = None
        self.windows = []
        self.monitors = []
        self.last_file = None
        self.close_after_save = False
        self._settings = None

        ff = self.cfg.get("ffmpeg_path")
        self.ff = ff if ff and os.path.isfile(ff) else find_ffmpeg()
        self.hw = self.cfg["hw_encoders"] if self.cfg.get("hw_for") == self.ff else None

        root.title(APP_NAME)
        here = app_dir()
        try:
            root.iconbitmap(default=os.path.join(here, "rec.ico"))
        except Exception:
            pass
        size = 32 if self.s < 1.3 else (48 if self.s < 1.8 else 64)
        try:
            self.logo = tk.PhotoImage(file=os.path.join(here, f"rec_{size}.png"))
        except Exception:
            self.logo = None
        root.configure(bg=BG)
        root.resizable(False, False)
        self._style()
        self._build()
        self._refresh_monitors()
        self._refresh_windows()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(150, self._poll)
        threading.Thread(target=self._hotkeys, daemon=True).start()
        if self.ff and self.hw is None:
            threading.Thread(target=self._probe, daemon=True).start()
        if not self.ff:
            root.after(500, self._ffmpeg_missing)

    def px(self, n):
        return int(n * self.s)

    # ---------- UI
    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure(".", background=BG, foreground=TEXT, font=FONT)
        st.configure("TCheckbutton", background=BG, focuscolor=BG)
        st.map("TCheckbutton", background=[("active", BG)])
        for w in ("TCombobox", "TEntry", "TSpinbox"):
            st.configure(w, fieldbackground=CARD, background=CARD, bordercolor=BORDER,
                         lightcolor=BORDER, darkcolor=BORDER, arrowcolor=MUTED,
                         padding=self.px(4))
        st.map("TCombobox", fieldbackground=[("readonly", CARD)],
               selectbackground=[("readonly", CARD)], selectforeground=[("readonly", TEXT)],
               bordercolor=[("focus", "#A8A8AF")])
        self.root.option_add("*TCombobox*Listbox.font", FONT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", SOFT_H)
        self.root.option_add("*TCombobox*Listbox.selectForeground", TEXT)

    def _section(self, parent, text):
        tk.Label(parent, text=text.upper(), bg=BG, fg=MUTED, font=("Segoe UI Semibold", 8)
                 ).pack(anchor="w", pady=(self.px(12), self.px(4)))

    def _build(self):
        px = self.px
        o = tk.Frame(self.root, bg=BG, padx=px(18), pady=px(14))
        o.pack(fill="both", expand=True)

        hdr = tk.Frame(o, bg=BG)
        hdr.pack(fill="x")
        if self.logo is not None:
            tk.Label(hdr, image=self.logo, bg=BG).pack(side="left")
        else:
            tk.Label(hdr, text="R", fg=ACCENT, bg=BG, font=("Segoe UI Black", 15, "italic")).pack(side="left")
        tk.Label(hdr, text="REC", fg=TEXT, bg=BG, font=("Segoe UI Black", 15)).pack(side="left", padx=(px(8), 0))
        FlatButton(hdr, "⚙", self.open_settings, bg=BG, hover=SOFT, fg=MUTED,
                   font=("Segoe UI Symbol", 13), padx=px(8), pady=0).pack(side="right")

        self._section(o, "Qué grabar")
        self.seg = Segmented(o, [("screen", "Pantalla"), ("window", "Ventana"), ("area", "Área")],
                             self.cfg["mode"], self._on_mode, self.s)
        self.seg.pack(fill="x")

        self.target = tk.Frame(o, bg=BG)
        self.target.pack(fill="x", pady=(px(8), 0))
        # pantalla
        self.f_screen = tk.Frame(self.target, bg=BG)
        self.mon_cb = ttk.Combobox(self.f_screen, state="readonly", width=40)
        self.mon_cb.pack(fill="x")
        self.mon_cb.bind("<<ComboboxSelected>>", lambda e: self._set("monitor", self.mon_cb.current()))
        # ventana
        self.f_window = tk.Frame(self.target, bg=BG)
        self.win_cb = ttk.Combobox(self.f_window, state="readonly", width=40,
                                   postcommand=self._refresh_windows)
        self.win_cb.pack(fill="x")
        # área
        self.f_area = tk.Frame(self.target, bg=BG)
        FlatButton(self.f_area, "Seleccionar área", lambda: self.select_area(self._set_area),
                   padx=px(12), pady=px(5)).pack(side="left")
        self.area_lbl = tk.Label(self.f_area, bg=BG, fg=MUTED, font=FONT_S)
        self.area_lbl.pack(side="left", padx=px(10))
        self._update_area_lbl()
        self._on_mode(self.cfg["mode"], save=False)

        self._section(o, "Sonido")
        snd = tk.Frame(o, bg=BG)
        snd.pack(fill="x")
        self.v_sys = tk.BooleanVar(value=self.cfg["sys_audio"])
        self.v_mic = tk.BooleanVar(value=self.cfg["mic_audio"])
        c1 = ttk.Checkbutton(snd, text="Sonido del sistema", variable=self.v_sys,
                             command=lambda: self._set("sys_audio", self.v_sys.get()))
        c1.pack(side="left")
        c2 = ttk.Checkbutton(snd, text="Micrófono", variable=self.v_mic, command=self._on_mic)
        c2.pack(side="left", padx=(px(16), 0))
        self.mic_row = tk.Frame(o, bg=BG)
        self.mic_cb = ttk.Combobox(self.mic_row, state="readonly", width=40, postcommand=self._fill_mics)
        self.mic_cb.set(self.cfg["mic_device"])
        self.mic_cb.bind("<<ComboboxSelected>>", lambda e: self._set("mic_device", self.mic_cb.get()))
        self.mic_row.pack(fill="x")
        if not pyaudio:
            c1.state(["disabled"])
            c2.state(["disabled"])
            self.v_sys.set(False)
            self.v_mic.set(False)
            tk.Label(o, text="Para grabar sonido ejecuta instalar.bat (falta pyaudiowpatch).",
                     bg=BG, fg=MUTED, font=FONT_S).pack(anchor="w", pady=(px(4), 0))
        self._on_mic(save=False)

        self._section(o, "Calidad")
        qr = tk.Frame(o, bg=BG)
        qr.pack(fill="x")
        self.q_cb = ttk.Combobox(qr, state="readonly", width=12, values=list(QUALITY))
        self.q_cb.set(self.cfg["quality"])
        self.q_cb.pack(side="left")
        self.q_cb.bind("<<ComboboxSelected>>", lambda e: self._set("quality", self.q_cb.get()))
        tk.Label(qr, text="FPS", bg=BG, fg=MUTED, font=FONT_S).pack(side="left", padx=(px(14), px(6)))
        self.fps_cb = ttk.Combobox(qr, state="readonly", width=5, values=["15", "24", "30", "60"])
        self.fps_cb.set(str(self.cfg["fps"]))
        self.fps_cb.pack(side="left")
        self.fps_cb.bind("<<ComboboxSelected>>", lambda e: self._set("fps", int(self.fps_cb.get())))
        self.q_info = tk.Label(qr, bg=BG, fg=MUTED, font=FONT_S)
        self.q_info.pack(side="left", padx=(px(12), 0))
        self._update_q_info()

        self._section(o, "Guardar en")
        fr = tk.Frame(o, bg=BG)
        fr.pack(fill="x")
        self.v_folder = tk.StringVar(value=self.cfg["folder"])
        e = ttk.Entry(fr, textvariable=self.v_folder, state="readonly")
        e.pack(side="left", fill="x", expand=True)
        FlatButton(fr, "Examinar", self.browse, padx=px(12), pady=px(4)).pack(side="left", padx=(px(6), 0))

        act = tk.Frame(o, bg=BG)
        act.pack(fill="x", pady=(px(18), 0))
        self.rec_btn = FlatButton(act, "●  Grabar", self.toggle_record, bg=ACCENT, hover=ACCENT_H,
                                  fg="white", font=("Segoe UI Semibold", 11), pady=px(9))
        self.rec_btn.pack(side="left", fill="x", expand=True)
        self.shot_btn = FlatButton(act, "Captura", self.take_screenshot, bg=DARK, hover=DARK_H,
                                   fg="white", font=("Segoe UI Semibold", 11), padx=px(18), pady=px(9))
        self.shot_btn.pack(side="left", padx=(px(8), 0))

        st = tk.Frame(o, bg=BG)
        st.pack(fill="x", pady=(px(10), 0))
        self.status = tk.Label(st, text="Listo", bg=BG, fg=MUTED, font=FONT_S, anchor="w",
                               justify="left", wraplength=px(300))
        self.status.pack(side="left", fill="x", expand=True)
        self.open_lbl = tk.Label(st, text="Abrir carpeta", bg=BG, fg=LINK, font=FONT_S, cursor="hand2")
        self.open_lbl.pack(side="right")
        self.open_lbl.bind("<Button-1>", lambda e: self.open_folder())

        tk.Label(o, text="Ctrl+Alt+R  grabar / detener     ·     Ctrl+Alt+S  captura",
                 bg=BG, fg="#AEAEB2", font=("Segoe UI", 8)).pack(pady=(px(12), 0))

    # ---------- helpers UI
    def _set(self, key, value):
        self.cfg[key] = value
        save_config(self.cfg)
        if key in ("quality", "fps", "encoder", "resolution", "fmt"):
            self._update_q_info()

    def _update_q_info(self):
        enc = self._resolve_encoder()
        res = self.cfg["resolution"]
        txt = ENCODER_NAMES.get(enc, enc).replace("CPU · x264", "CPU")
        if res != "Original":
            txt = f"{res} · " + txt
        self.q_info.config(text=f"{self.cfg['fmt'].upper()} · {txt}")

    def set_status(self, text, color=MUTED):
        self.status.config(text=text, fg=color)

    def _on_mode(self, mode, save=True):
        for f in (self.f_screen, self.f_window, self.f_area):
            f.pack_forget()
        {"screen": self.f_screen, "window": self.f_window, "area": self.f_area}[mode].pack(fill="x")
        if save:
            self._set("mode", mode)
        else:
            self.cfg["mode"] = mode

    def _on_mic(self, save=True):
        if self.v_mic.get():
            self.mic_cb.pack(fill="x", pady=(self.px(6), 0))
        else:
            self.mic_cb.pack_forget()
        if save:
            self._set("mic_audio", self.v_mic.get())

    def _fill_mics(self):
        self.mic_cb["values"] = list_mics()

    def _refresh_monitors(self):
        self.monitors = list_monitors()
        vx, vy, vw, vh = virtual_screen()
        vals = [f"Todas las pantallas  ·  {vw}×{vh}"]
        for i, (x, y, w, h, prim) in enumerate(self.monitors, 1):
            vals.append(f"Pantalla {i}  ·  {w}×{h}" + ("  (principal)" if prim else ""))
        self.mon_cb["values"] = vals
        idx = self.cfg.get("monitor", 1)
        if len(self.monitors) == 1:
            idx = 1
        self.mon_cb.current(idx if 0 <= idx < len(vals) else 1)

    def _refresh_windows(self):
        prev = None
        i = self.win_cb.current()
        if 0 <= i < len(self.windows):
            prev = self.windows[i][0]
        self.windows = list_windows()
        self.win_cb["values"] = [t if len(t) <= 60 else t[:57] + "…" for _, t in self.windows]
        if prev is not None:
            for j, (h, _) in enumerate(self.windows):
                if h == prev:
                    self.win_cb.current(j)
                    return
        if not self.windows:
            self.win_cb.set("")
        elif self.win_cb.current() < 0:
            self.win_cb.set("Elige una ventana…")

    def _set_area(self, region):
        if region:
            self._set("area", list(norm_region(*region)))
            self._update_area_lbl()
        self._show_main()

    def _update_area_lbl(self):
        a = self.cfg.get("area")
        self.area_lbl.config(text=f"{a[2]} × {a[3]}   en  ({a[0]}, {a[1]})" if a else "Ninguna seleccionada")

    def browse(self):
        d = filedialog.askdirectory(initialdir=self.cfg["folder"] if os.path.isdir(self.cfg["folder"])
                                    else os.path.expanduser("~"), title="Elegir carpeta de destino")
        if d:
            d = os.path.normpath(d)
            self.v_folder.set(d)
            self._set("folder", d)

    def open_folder(self):
        try:
            if self.last_file and os.path.isfile(self.last_file):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(self.last_file)])
            else:
                os.makedirs(self.cfg["folder"], exist_ok=True)
                os.startfile(self.cfg["folder"])
        except Exception as e:
            self.set_status(f"No se pudo abrir la carpeta: {e}", ACCENT)

    def _hide_main(self):
        self.root.withdraw()

    def _show_main(self):
        if self.state in ("idle", "saving"):
            self.root.deiconify()
            self.root.lift()

    # ---------- ffmpeg / codificador
    def _probe(self):
        hw = probe_hw_encoders(self.ff)
        self.uiq.put(("hw", hw))

    def _resolve_encoder(self):
        e = self.cfg["encoder"]
        hw = self.hw or []
        if e == "auto":
            for h in HW_ORDER:
                if h in hw:
                    return h
            return "libx264"
        if e != "libx264" and self.hw is not None and e not in hw:
            return "libx264"
        return e

    def _ffmpeg_missing(self):
        if messagebox.askyesno(APP_NAME, "No encuentro ffmpeg, que es lo que graba el vídeo.\n\n"
                               "¿Lo instalo ahora? Se abrirá una ventana (1-2 minutos).\n"
                               "También puedes indicar dónde está en Configuración."):
            subprocess.Popen('cmd /c winget install -e --id Gyan.FFmpeg --accept-package-agreements '
                             '--accept-source-agreements & echo. & echo Listo, vuelve a REC. & pause',
                             creationflags=CREATE_NEW_CONSOLE)
            self.set_status("Instalando ffmpeg… Cuando termine, pulsa Grabar.")

    def _check_ff(self):
        if self.ff and os.path.isfile(self.ff):
            return True
        self.ff = find_ffmpeg()
        if self.ff:
            self._set("ffmpeg_path", self.ff)
            threading.Thread(target=self._probe, daemon=True).start()
            return True
        self._ffmpeg_missing()
        return False

    # ---------- región
    def select_area(self, done):
        self._hide_main()
        self.root.after(200, lambda: AreaSelector(self.root, done))

    def _get_region(self, cont, fresh_area=False):
        m = self.cfg["mode"]
        if m == "screen":
            self._refresh_monitors()
            i = self.mon_cb.current()
            cont(virtual_screen() if i <= 0 else self.monitors[i - 1][:4])
        elif m == "window":
            i = self.win_cb.current()
            if i < 0 or i >= len(self.windows) or not user32.IsWindow(self.windows[i][0]):
                self._show_main()
                self._refresh_windows()
                self.set_status("Elige primero la ventana que quieres grabar.", ACCENT)
                return cont(None)
            hwnd = self.windows[i][0]
            focus_window(hwnd)
            self.root.after(400, lambda: cont(window_rect(hwnd)))
        else:
            a = self.cfg.get("area")
            if a and not fresh_area:
                cont(tuple(a))
            else:
                AreaSelector(self.root, cont)

    # ---------- grabación
    def toggle_record(self):
        if self.state == "idle":
            self.start_record()
        elif self.state == "recording":
            self.stop_record()

    def start_record(self):
        if self.state != "idle" or not self._check_ff():
            return
        self.state = "starting"
        self.rec_btn.set_enabled(False)
        if self.cfg["minimize"] or self.cfg["mode"] in ("window", "area"):
            self._hide_main()
        self.root.after(250, lambda: self._get_region(self._after_region))

    def _cancel_start(self, msg=None):
        self.state = "idle"
        self.rec_btn.set_enabled(True)
        self._show_main()
        if msg:
            self.set_status(msg, ACCENT)

    def _after_region(self, region):
        if not region:
            return self._cancel_start(None)
        if self.cfg["mode"] == "area" and not self.cfg.get("area"):
            self._set("area", list(norm_region(*region)))
            self._update_area_lbl()
        region = norm_region(*region)
        if region[2] < 16 or region[3] < 16:
            return self._cancel_start("La zona a grabar es demasiado pequeña o está fuera de pantalla.")
        n = int(self.cfg["countdown"])
        if n > 0:
            c = (region[0] + region[2] / 2, region[1] + region[3] / 2)
            Countdown(self.root, n, c, lambda: self._begin(region),
                      lambda: self._cancel_start("Grabación cancelada."), self.s)
        else:
            self._begin(region)

    def _begin(self, region, encoder=None):
        tmpdir = os.path.join(tempfile.gettempdir(), "REC")
        os.makedirs(tmpdir, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.session = {"stamp": stamp, "region": region, "tmpdir": tmpdir,
                        "video": os.path.join(tmpdir, f"v_{stamp}.mkv"), "audio_err": []}
        self.audio = None
        want_sys = bool(pyaudio) and self.v_sys.get() and self.cfg["fmt"] != "gif"
        want_mic = bool(pyaudio) and self.v_mic.get() and self.cfg["fmt"] != "gif"
        if want_sys or want_mic:
            try:
                self.audio = AudioSession(want_sys, want_mic, self.cfg["mic_device"], tmpdir, stamp)
                self.audio.start()
                self.session["audio_err"] = list(self.audio.errors)
            except Exception as e:
                self.session["audio_err"] = [f"audio ({e})"]
                self.audio = None
        enc = encoder or self._resolve_encoder()
        self.variant_ok = False
        self.rec = VideoRecorder(self.ff, self.cfg, region, self.session["video"], enc,
                                 int(self.cfg.get("capture_variant", 0)) % N_VARIANTS)
        try:
            self.rec.start()
        except Exception as e:
            if self.audio:
                self.audio.stop()
            return self._cancel_start(f"No se pudo iniciar ffmpeg: {e}")
        self.t_start = time.time()
        self.state = "recording"
        self.rec_btn.set_enabled(True)
        self.rec_btn.restyle(text="■  Detener  00:00", bg=DARK, hover=DARK_H)
        if self.cfg["floating_bar"]:
            self.float_bar = FloatBar(self)
        elif not self.cfg["minimize"] and self.cfg["mode"] == "screen":
            self._show_main_rec()
        msg = "Grabando…"
        if self.session["audio_err"]:
            msg += "  Sin " + ", ".join(self.session["audio_err"])
        self.set_status(msg, ACCENT)

    def _show_main_rec(self):
        self.root.deiconify()

    def stop_record(self):
        if self.state != "recording":
            return
        self.state = "saving"
        if self.float_bar:
            self.float_bar.destroy()
            self.float_bar = None
        self.rec_btn.set_enabled(False)
        self.rec_btn.restyle(text="Guardando…", bg=SOFT, hover=SOFT)
        self.set_status("Guardando el vídeo…")
        self._show_main()
        threading.Thread(target=self._finish, daemon=True).start()

    def _finish(self):
        ses, rec, audio = self.session, self.rec, self.audio
        rec.stop()
        if audio:
            audio.stop()
        fmt = self.cfg["fmt"]
        folder = self.cfg["folder"]
        try:
            os.makedirs(folder, exist_ok=True)
        except Exception:
            folder = os.path.join(os.path.expanduser("~"), "Videos")
            os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, f"REC_{ses['stamp']}.{fmt}")
        tracks = [(t.path, t.t0) for t in (audio.tracks if audio else []) if t.valid()]
        video = ses["video"]
        if not os.path.isfile(video) or os.path.getsize(video) < 1024:
            self._log_attempt(rec)
            self.uiq.put(("saved", False, "No se grabó vídeo.\n" + rec.tail(3)))
            return
        cmd = build_final_cmd(self.ff, video, tracks, rec.video_t0(), out, fmt,
                              int(self.cfg["audio_offset_ms"]), self.cfg["fps"])
        r = run_hidden(cmd)
        if r.returncode == 0 and os.path.isfile(out):
            for p in [video] + [t[0] for t in tracks] + \
                     [t.path for t in (audio.tracks if audio else [])]:
                try:
                    os.remove(p)
                except Exception:
                    pass
            self.uiq.put(("saved", True, out))
        else:
            err = r.stderr.decode("utf-8", "replace")
            log_error(" ".join(cmd) + "\n\n" + err)
            backup = os.path.join(folder, f"REC_{ses['stamp']}_sin_procesar.mkv")
            try:
                shutil.move(video, backup)
                self.uiq.put(("saved", False, f"No se pudo terminar el archivo; se guardó el vídeo "
                                              f"sin procesar:\n{os.path.basename(backup)}"))
            except Exception:
                self.uiq.put(("saved", False, "Error al guardar. Revisa " + ERROR_LOG))

    # ---------- captura
    def take_screenshot(self):
        if self.state in ("starting", "saving") or not self._check_ff():
            return
        if self.state == "idle":
            self._hide_main()
        fresh = self.state == "idle"  # grabando: usa el área guardada
        self.root.after(250, lambda: self._get_region(self._shot, fresh_area=fresh))

    def _shot(self, region):
        if not region:
            return self._show_main()
        region = norm_region(*region, even=False)
        if region[2] < 2 or region[3] < 2:
            return self._show_main()
        folder = self.cfg["folder"]
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        path = os.path.join(folder, f"Captura_{stamp}.{self.cfg['shot_fmt']}")

        def work():
            try:
                os.makedirs(folder, exist_ok=True)
                first = int(self.cfg.get("capture_variant", 0)) % N_VARIANTS
                order = [first] + [v for v in range(N_VARIANTS) if v != first]
                ok, err = False, ""
                for v in order:
                    r = run_hidden(build_shot_cmd(self.ff, region, path, self.cfg["shot_cursor"], v),
                                   timeout=20)
                    if r.returncode == 0 and os.path.isfile(path):
                        ok = True
                        if v != first:
                            self.uiq.put(("variant", v))
                        break
                    err += f"[variante {v}]\n" + r.stderr.decode("utf-8", "replace")[-600:] + "\n"
                self.uiq.put(("shot", ok, path if ok else err))
            except Exception as e:
                self.uiq.put(("shot", False, str(e)))

        self.root.after(150, lambda: threading.Thread(target=work, daemon=True).start())

    # ---------- bucle UI
    def _poll(self):
        try:
            while True:
                msg = self.uiq.get_nowait()
                self._handle(msg)
        except queue.Empty:
            pass
        if self.state == "recording":
            el = fmt_time(time.time() - self.t_start)
            self.rec_btn.config(text=f"■  Detener  {el}")
            if self.float_bar:
                self.float_bar.tick(el)
            if self.rec and not self.rec.alive():
                self._recorder_died()
            elif self.rec and not self.variant_ok and time.time() - self.rec.t_launch > 4:
                self.variant_ok = True  # esta forma de capturar funciona: recordarla
                if self.cfg.get("capture_variant", 0) != self.rec.variant:
                    self._set("capture_variant", self.rec.variant)
        self.root.after(250 if self.state == "recording" else 150, self._poll)

    def _log_attempt(self, rec):
        ses = self.session if self.session is not None else {}
        ses.setdefault("log", []).append(
            f"--- intento: captura {rec.variant}, codificador {rec.encoder} ---\n" + rec.report())
        log_error("ffmpeg: " + str(self.ff) + "\n\n" + "\n\n".join(ses["log"]))

    def _recorder_died(self):
        rec = self.rec
        quick = time.time() - rec.t_launch < 6
        tried = self.session.setdefault("tried", set())
        tried.add((rec.variant, rec.encoder))
        if quick:
            nxt = None
            if rec.input_failed() or rec.encoder == "libx264":
                # ffmpeg no aceptó la forma de capturar: probamos la siguiente
                for v in range(N_VARIANTS):
                    if (v, rec.encoder) not in tried:
                        nxt = (v, rec.encoder)
                        break
            if nxt is None and rec.encoder != "libx264":
                # falló el codificador por GPU: seguimos con CPU
                self.hw = [h for h in (self.hw or []) if h != rec.encoder]
                self._set("hw_encoders", self.hw)
                nxt = (rec.variant, "libx264")
            if nxt and nxt not in tried:
                self._log_attempt(rec)
                self.rec = VideoRecorder(self.ff, self.cfg, rec.region, self.session["video"],
                                         nxt[1], nxt[0])
                self.rec.start()
                return
        if os.path.isfile(self.session["video"]) and os.path.getsize(self.session["video"]) > 1024:
            self.stop_record()  # se cortó: guardamos lo que haya
            return
        self._log_attempt(rec)
        if self.audio:
            self.audio.stop()
        if self.float_bar:
            self.float_bar.destroy()
            self.float_bar = None
        self.state = "idle"
        self.rec_btn.restyle(text="●  Grabar", bg=ACCENT, hover=ACCENT_H)
        self.rec_btn.set_enabled(True)
        self._show_main()
        self.set_status("ffmpeg no pudo grabar:\n" + rec.errors(3) +
                        "\n(Detalle: ⚙ → Ver último error)", ACCENT)

    def _handle(self, msg):
        kind = msg[0]
        if kind == "variant":
            self._set("capture_variant", msg[1])
        elif kind == "hw":
            self.hw = msg[1]
            self.cfg["hw_encoders"], self.cfg["hw_for"] = self.hw, self.ff
            save_config(self.cfg)
            self._update_q_info()
            if self._settings:
                self._settings.refresh_encoders()
        elif kind == "saved":
            ok, info = msg[1], msg[2]
            self.state = "idle"
            self.rec_btn.restyle(text="●  Grabar", bg=ACCENT, hover=ACCENT_H)
            self.rec_btn.set_enabled(True)
            self._show_main()
            if ok:
                self.last_file = info
                size = os.path.getsize(info) / (1024 * 1024)
                note = ""
                if self.session and self.session.get("audio_err"):
                    note = "  (sin " + ", ".join(self.session["audio_err"]) + ")"
                self.set_status(f"Guardado: {os.path.basename(info)}  ·  {size:.1f} MB{note}", TEXT)
            else:
                self.set_status(info, ACCENT)
            if self.close_after_save:
                self.root.destroy()
        elif kind == "shot":
            ok, info = msg[1], msg[2]
            if self.state == "idle":
                self._show_main()
            if ok:
                self.last_file = info
                if self.state == "idle":
                    self.set_status(f"Captura guardada: {os.path.basename(info)}", TEXT)
            else:
                log_error(info)
                self.set_status("No se pudo sacar la captura.", ACCENT)

    # ---------- atajos globales
    def _hotkeys(self):
        MOD = 0x0001 | 0x0002 | 0x4000  # ALT | CTRL | NOREPEAT
        ok_r = user32.RegisterHotKey(None, 1, MOD, ord("R"))
        ok_s = user32.RegisterHotKey(None, 2, MOD, ord("S"))
        if not (ok_r or ok_s):
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                self.uiq.put(("hotkey", msg.wParam))

    def on_close(self):
        if self.state == "recording":
            if messagebox.askyesno(APP_NAME, "Se está grabando. ¿Detener, guardar y salir?"):
                self.close_after_save = True
                self.stop_record()
            return
        if self.state == "saving":
            self.close_after_save = True
            return
        self.root.destroy()

    def open_settings(self):
        if self._settings and self._settings.top.winfo_exists():
            self._settings.top.lift()
            return
        self._settings = Settings(self)


# intercepta los atajos en el bucle de mensajes
_orig_handle = App._handle


def _handle_with_hotkeys(self, msg):
    if msg[0] == "hotkey":
        if msg[1] == 1:
            self.toggle_record()
        elif msg[1] == 2:
            self.take_screenshot()
        return
    _orig_handle(self, msg)


App._handle = _handle_with_hotkeys


# ---------------------------------------------------------------- ajustes
class Settings:
    def __init__(self, app):
        self.app = app
        px = app.px
        t = self.top = tk.Toplevel(app.root)
        t.title("Configuración")
        t.configure(bg=BG)
        t.resizable(False, False)
        t.transient(app.root)
        b = tk.Frame(t, bg=BG, padx=px(20), pady=px(14))
        b.pack(fill="both")
        self.b = b
        self.row = 0
        cfg = app.cfg

        self._head("Vídeo")
        self._combo("Formato", "fmt", [("mp4", "MP4 (recomendado)"), ("mkv", "MKV (a prueba de cortes)"),
                                       ("gif", "GIF (sin sonido, ligero)")])
        self._combo("Resolución", "resolution", [(k, k if k != "Original" else "Original (sin reducir)")
                                                  for k in RESOLUTIONS])
        self.enc_cb = self._combo("Codificador", "encoder", self._enc_options())
        self._combo("Velocidad (CPU)", "cpu_preset", [(k, k) for k in CPU_PRESETS])
        self._check("Mostrar el cursor en el vídeo", "cursor")

        self._head("Grabación")
        self._combo("Cuenta atrás", "countdown", [(0, "Sin cuenta atrás"), (3, "3 segundos"),
                                                  (5, "5 segundos"), (10, "10 segundos")])
        self._check("Ocultar esta ventana al grabar", "minimize")
        self._check("Mostrar barra flotante con botón Detener", "floating_bar")
        tk.Label(b, text="Ajuste de sincronía del audio (ms)", bg=BG, fg=TEXT, font=FONT
                 ).grid(row=self.row, column=0, sticky="w", pady=px(3))
        self.v_off = tk.StringVar(value=str(cfg["audio_offset_ms"]))
        sp = ttk.Spinbox(b, from_=-2000, to=2000, increment=50, textvariable=self.v_off, width=8,
                         command=self._save_off)
        sp.grid(row=self.row, column=1, sticky="w", pady=px(3))
        sp.bind("<FocusOut>", lambda e: self._save_off())
        self.row += 1

        self._head("Capturas")
        self._combo("Formato", "shot_fmt", [("png", "PNG (sin pérdida)"), ("jpg", "JPG (más ligero)")])
        self._check("Incluir el cursor en las capturas", "shot_cursor")

        self._head("ffmpeg")
        fr = tk.Frame(b, bg=BG)
        fr.grid(row=self.row, column=0, columnspan=2, sticky="we")
        self.ff_lbl = tk.Label(fr, text=app.ff or "No encontrado", bg=BG,
                               fg=MUTED if app.ff else ACCENT, font=FONT_S, wraplength=px(300),
                               justify="left", anchor="w")
        self.ff_lbl.pack(side="left", fill="x", expand=True)
        FlatButton(fr, "Buscar…", self._pick_ff, padx=px(10), pady=px(3), font=FONT_S).pack(side="right")
        self.row += 1
        err = tk.Label(b, text="Ver último error", bg=BG, fg=LINK, font=FONT_S, cursor="hand2")
        err.grid(row=self.row, column=0, sticky="w", pady=(px(4), 0))
        err.bind("<Button-1>", lambda e: os.path.isfile(ERROR_LOG) and os.startfile(ERROR_LOG))
        self.row += 1

        foot = tk.Frame(b, bg=BG)
        foot.grid(row=self.row, column=0, columnspan=2, sticky="we", pady=(px(16), 0))
        FlatButton(foot, "Restablecer", self._reset, bg=BG, hover=SOFT, fg=MUTED, font=FONT_S,
                   padx=px(8), pady=px(4)).pack(side="left")
        FlatButton(foot, "Listo", self.close, bg=DARK, hover=DARK_H, fg="white", font=FONT_B,
                   padx=px(20), pady=px(6)).pack(side="right")
        t.protocol("WM_DELETE_WINDOW", self.close)
        t.update_idletasks()
        r = app.root
        t.geometry(f"+{r.winfo_rootx() + px(30)}+{r.winfo_rooty() + px(30)}")

    def _head(self, text):
        tk.Label(self.b, text=text.upper(), bg=BG, fg=MUTED, font=("Segoe UI Semibold", 8)).grid(
            row=self.row, column=0, columnspan=2, sticky="w",
            pady=(self.app.px(12 if self.row else 0), self.app.px(4)))
        self.row += 1

    def _combo(self, label, key, options):
        px = self.app.px
        tk.Label(self.b, text=label, bg=BG, fg=TEXT, font=FONT).grid(row=self.row, column=0,
                                                                     sticky="w", pady=px(3))
        cb = ttk.Combobox(self.b, state="readonly", width=28)
        cb.grid(row=self.row, column=1, sticky="we", pady=px(3), padx=(px(16), 0))
        cb._opts = options
        cb["values"] = [l for _, l in options]
        self._select(cb, self.app.cfg[key])

        def on_sel(e):
            self.app._set(key, cb._opts[cb.current()][0])

        cb.bind("<<ComboboxSelected>>", on_sel)
        self.row += 1
        return cb

    @staticmethod
    def _select(cb, value):
        for i, (v, _) in enumerate(cb._opts):
            if v == value:
                cb.current(i)
                return
        cb.current(0)

    def _check(self, label, key):
        v = tk.BooleanVar(value=self.app.cfg[key])
        ttk.Checkbutton(self.b, text=label, variable=v, command=lambda: self.app._set(key, v.get())
                        ).grid(row=self.row, column=0, columnspan=2, sticky="w", pady=self.app.px(3))
        self.row += 1

    def _enc_options(self):
        hw = self.app.hw
        auto = ENCODER_NAMES["auto"]
        if hw is None:
            auto += " – detectando…"
        elif hw:
            auto += f" → {ENCODER_NAMES[[h for h in HW_ORDER if h in hw][0]]}"
        else:
            auto += " → CPU"
        opts = [("auto", auto), ("libx264", "CPU · x264 (máxima compatibilidad)")]
        opts += [(h, ENCODER_NAMES[h]) for h in HW_ORDER if hw and h in hw]
        return opts

    def refresh_encoders(self):
        try:
            self.enc_cb._opts = self._enc_options()
            self.enc_cb["values"] = [l for _, l in self.enc_cb._opts]
            self._select(self.enc_cb, self.app.cfg["encoder"])
        except Exception:
            pass

    def _save_off(self):
        try:
            self.app._set("audio_offset_ms", int(float(self.v_off.get())))
        except ValueError:
            pass

    def _pick_ff(self):
        p = filedialog.askopenfilename(parent=self.top, title="Ubicación de ffmpeg.exe",
                                       filetypes=[("ffmpeg", "ffmpeg.exe"), ("Programas", "*.exe")])
        if p:
            p = os.path.normpath(p)
            self.app.ff = p
            self.app._set("ffmpeg_path", p)
            self.app.hw = None
            self.ff_lbl.config(text=p, fg=MUTED)
            self.refresh_encoders()
            threading.Thread(target=self.app._probe, daemon=True).start()

    def _reset(self):
        keep = {k: self.app.cfg[k] for k in ("folder", "ffmpeg_path", "hw_encoders", "hw_for", "area")}
        self.app.cfg = dict(DEFAULTS, **keep)
        save_config(self.app.cfg)
        self.app.q_cb.set(self.app.cfg["quality"])
        self.app.fps_cb.set(str(self.app.cfg["fps"]))
        self.app._update_q_info()
        self.top.destroy()
        self.app._settings = Settings(self.app)

    def close(self):
        self._save_off()
        self.top.destroy()
        self.app._settings = None


def main():
    if sys.platform != "win32":
        print("Este programa es para Windows.")
        return
    _setup_win32()
    set_dpi_aware()
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("REC.ScreenRecorder")
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
