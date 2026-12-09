# SPDX-License-Identifier: EUPL-1.2
# © 2026 Generalitat de Catalunya · Departament d'Educació i Formació Professional
#
# Reconstrucció funcional del codi de Connector Microbit-ThingSpeak-Serial v5.1.4.
# Basada en el bytecode CPython 3.12 extret de l'EXE original (SHA-256 documentat
# al README). No és el fitxer .py original, que no s'ha pogut recuperar literalment.
# L'actiu gràfic institucional de l'EXE no s'inclou en aquest repositori.
"""Pont USB/sèrie entre una BBC micro:bit i els camps d'un canal ThingSpeak."""

from __future__ import annotations

import json
import binascii
import math
import re
import os
import sys
import threading
import time
import webbrowser
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

import requests
import serial
from serial.tools import list_ports

APP_NAME = "Connector Microbit-ThingSpeak-Serial v5.1.12 NOMS (beta)"
APP_VERSION = "5.1.12-noms-beta"
PROJECT_NAME = "Estació Meteorològica en Xarxa"
AUTHOR = "Ignasi Sánchez Rodríguez"
PROGRAM_NAME = "Mentoria 4.0"
COPYRIGHT_NOTICE = (
    "© 2026 Generalitat de Catalunya · Departament d’Educació "
    "i Formació Professional"
)
LICENSE_NAME = "EUPL 1.2"
LICENSE_URL = (
    "https://interoperable-europe.ec.europa.eu/sites/default/files/"
    "inline-files/EUPL%20v1_2%20ES.txt"
)
LEGACY_CONFIG_FILE = "microbit_thingspeak_config.json"
PORTABLE_CONFIG_FILE = "microbit_thingspeak_noms_portable.json"
APP_CONFIG_FOLDER = "Microbit-ThingSpeak-Gateway"
BAUD = 115200
DEFAULT_INTERVAL = 15
MAX_LINE = 512
PARTIAL_TIMEOUT = 2.0
RETRY_DELAY = 2.0
GUIDE_URL = "https://makecode.microbit.org/device/usb/webusb"
WEBUSB_HINT = "A MakeCode: fletxa al costat de Transfereix > Desconnecta. No treguis el cable USB."


def app_dir() -> str:
    """Directori de l'executable o del fitxer Python en desenvolupament."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def appdata_dir() -> str:
    """Carpeta personal on es desa la configuració, fora de Program Files."""
    base = os.environ.get("APPDATA") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return os.path.join(base, APP_CONFIG_FOLDER)


SHARED_CONFIG_PATH = os.path.join(appdata_dir(), "config.json")
USER_CONFIG_PATH = os.path.join(appdata_dir(), "config-noms.json")
LEGACY_CONFIG_PATH = os.path.join(app_dir(), LEGACY_CONFIG_FILE)
PORTABLE_CONFIG_PATH = os.path.join(app_dir(), PORTABLE_CONFIG_FILE)


def read_config_file(path: str) -> dict | None:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        return None
    return None


def load_config() -> dict:
    """Prioritat: configuració portable, AppData, format antic."""
    cfg = {"api_key": "", "interval": DEFAULT_INTERVAL}
    for path in (PORTABLE_CONFIG_PATH, USER_CONFIG_PATH, LEGACY_CONFIG_PATH):
        data = read_config_file(path)
        if data is None:
            continue
        cfg.update(data)
        if path == LEGACY_CONFIG_PATH and cfg.get("api_key"):
            try:
                save_config(cfg)
            except OSError:
                pass
        return cfg
    # Import only the existing API key and interval, not CSV mode or mappings.
    old = read_config_file(SHARED_CONFIG_PATH) or {}
    for key in ("api_key", "interval"):
        if key in old:
            cfg[key] = old[key]
    return cfg


def save_config(cfg: dict) -> None:
    """Desament atòmic; el mode portable només s'activa si existeix el fitxer."""
    path = (
        PORTABLE_CONFIG_PATH
        if os.path.isfile(PORTABLE_CONFIG_PATH)
        else USER_CONFIG_PATH
    )
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp_path = path + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def find_microbit_port() -> str | None:
    """Identify micro:bit by USB hardware ID, regardless of driver language."""
    ports = list(list_ports.comports())
    for port in ports:
        hwid = str(getattr(port, "hwid", "") or "").upper()
        if (getattr(port, "vid", None), getattr(port, "pid", None)) == (0x0D28, 0x0204):
            return port.device
        if re.search(r"(?:VID:PID=0D28:0204|VID_0D28&PID_0204)(?![0-9A-F])", hwid):
            return port.device
    for port in ports:
        if getattr(port, "vid", None) is not None and getattr(port, "pid", None) is not None:
            continue
        text = " ".join(str(getattr(port, attr, "") or "") for attr in
                        ("description", "manufacturer", "product", "hwid")).lower()
        if any(key in text for key in ("micro:bit", "microbit", "cmsis-dap", "mbed")):
            return port.device
    # Do not silently select an unrelated serial device.
    return None


NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
LABEL = re.compile(r"[^\W\d_][\w .-]{0,63}\Z", re.UNICODE)


def is_numeric(text: str) -> bool:
    try:
        return bool(NUMBER.fullmatch(text)) and math.isfinite(float(text))
    except (ValueError, OverflowError):
        return False


def parse_frame(raw: bytes, expected_fields: int = 0):
    """Legacy numeric CSV, optional label, or @CSV*CRC16 (CCITT-FALSE)."""
    if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
        raise ValueError("Línia incompleta o massa llarga")
    try:
        line = raw.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError as exc:
        raise ValueError("UTF-8 incorrecte") from exc
    protected = line.startswith("@")
    body = line
    if protected:
        body, sep, checksum = line[1:].rpartition("*")
        if not sep or not re.fullmatch(r"[0-9A-Fa-f]{4}", checksum):
            raise ValueError("Checksum absent o mal format")
        if binascii.crc_hqx(body.encode("utf-8"), 0xFFFF) != int(checksum, 16):
            raise ValueError("Checksum incorrecte")
    elif "*" in line or "@" in line:
        raise ValueError("Trama protegida incompleta")
    parts = [x.strip() for x in body.split(",")]
    if parts and LABEL.fullmatch(parts[0]) and not is_numeric(parts[0]):
        parts = parts[1:]
    if not 1 <= len(parts) <= 8 or not all(is_numeric(x) for x in parts):
        raise ValueError("CSV no numèric o camps buits")
    if expected_fields and len(parts) != expected_fields:
        raise ValueError(f"S'esperaven {expected_fields} camps")
    return line, parts


def parse_named(raw):
    """MakeCode serial.writeValue: name:value, one complete line."""
    if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
        return None
    try:
        line = raw.decode("utf-8", errors="strict").strip()
    except UnicodeDecodeError:
        return None
    name, sep, value = line.partition(":")
    name, value = name.strip(), value.strip()
    if not sep or not re.fullmatch(r"[^,:\r\n\x00-\x1f]{1,64}", name) or not is_numeric(value):
        return None
    return name, value


def normalize_mapping(mapping):
    result = {}
    if isinstance(mapping, dict):
        for field in map(str, range(1, 9)):
            name = mapping.get(field)
            if isinstance(name, str) and name.strip() and name not in result.values():
                result[field] = name
    return result


class NamedBatch:
    def __init__(self):
        self.mapping = {}
        self.pending = {}

    def configure(self, mapping):
        mapping = normalize_mapping(mapping)
        if mapping != self.mapping:
            self.mapping = mapping
            self.pending.clear()

    def ingest(self, name, value, now):
        if name in self.mapping.values():
            self.pending[name] = (value, now)
        self.pending = {n: v for n, v in self.pending.items() if now - v[1] <= 120}
        if self.mapping and all(n in self.pending for n in self.mapping.values()):
            return {f"field{k}": self.pending[n][0] for k, n in self.mapping.items()}
        return None

    def clear(self):
        self.pending.clear()


class ReadingCadence:
    """Learn per-sensor serial arrival intervals, not ThingSpeak upload intervals."""
    def __init__(self):
        self.last = {}
        self.gaps = {}

    def observe(self, name, now):
        previous = self.last.get(name)
        self.last[name] = now
        if previous is not None:
            gap = now - previous
            if gap >= 0.1:
                history = self.gaps.setdefault(name, [])
                history.append(gap)
                del history[:-3]

    def period(self, name):
        history = self.gaps.get(name, [])
        if len(history) < 2:
            return None
        ordered = sorted(history)
        # Adapt immediately to a longer observed interval; otherwise use a
        # short median to smooth jitter and learn shorter programs.
        return max(history[-1], ordered[len(ordered)//2])

    def overdue(self, name, now):
        period = self.period(name)
        return period is not None and now-self.last[name] > max(45, period*1.5)

    def reset(self):
        self.last.clear()
        self.gaps.clear()


def format_period(seconds):
    if seconds >= 3600:
        return f"{seconds/3600:.1f} h"
    if seconds >= 60:
        return f"{seconds/60:.1f} min"
    return f"{seconds:.1f} s"


def sample_state(sample, sent, period, overdue, paused, connected):
    if paused:
        return "Pausat"
    if not connected:
        return "Port desconnectat"
    if sample is None:
        return "Pendent de primera lectura"
    if overdue:
        return "Lectura endarrerida"
    if sent == sample[1]:
        return "Enviat · esperant següent"
    return "Rebut · pendent d'enviament"


class PartialBatch:
    """Collect fresh mapped samples; never reuse an accepted/attempted batch."""
    def __init__(self, freshness=30):
        self.mapping = {}
        self.pending = {}
        self.freshness = freshness
        self.first_at = None

    def configure(self, mapping):
        mapping = normalize_mapping(mapping)
        if mapping != self.mapping:
            self.mapping = mapping
            self.clear()

    def ingest(self, name, value, now):
        if name not in self.mapping.values():
            return
        self.expire(now)
        if not self.pending:
            self.first_at = now
        self.pending[name] = (value, now)

    def expire(self, now):
        self.pending = {n: v for n, v in self.pending.items() if 0 <= now-v[1] <= self.freshness}
        if not self.pending:
            self.first_at = None

    def ready(self, now, last_attempt, interval):
        self.expire(now)
        if not self.pending or now-last_attempt < interval:
            return {}
        # Give adjacent serial.writeValue lines time to arrive together.
        if len(self.pending) < len(self.mapping) and now-self.first_at < 1:
            return {}
        return {"field"+k: self.pending[n][0] for k,n in self.mapping.items() if n in self.pending}

    def clear(self):
        self.pending.clear()
        self.first_at = None


class FrameReader:
    """Bounded newline framing; never publish partial lines after timeout."""
    def __init__(self):
        self.pending = b""
        self.last_chunk = 0.0
        self.resync = True  # opening mid-frame: discard up to the first newline

    def feed(self, chunk: bytes, now: float):
        frames = []
        rejected = 0
        if self.pending and now - self.last_chunk >= PARTIAL_TIMEOUT:
            self.pending = b""
            self.resync = True
            rejected += 1
        if not chunk:
            return frames, rejected
        self.last_chunk = now
        parts = chunk.split(b"\n")
        for i, part in enumerate(parts):
            if i < len(parts) - 1:
                part += b"\n"
            elif not part:
                continue
            if self.resync:
                if part.endswith(b"\n"):
                    self.resync = False
                continue
            self.pending += part
            if len(self.pending) > MAX_LINE:
                self.pending = b""
                self.resync = not part.endswith(b"\n")
                rejected += 1
            elif part.endswith(b"\n"):
                frames.append(self.pending)
                self.pending = b""
        return frames, rejected


def valid_channel_id(value):
    value = str(value or "")
    return value if re.fullmatch(r"[1-9][0-9]{0,11}", value) else ""


def identify_channel(write_key):
    """One status-only entry, never a fake measurement."""
    response = requests.post(
        "https://api.thingspeak.com/update.json",
        data={"api_key": write_key, "status": "Connector MeteoEscoles inicialitzat"},
        timeout=10,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or int(data.get("entry_id") or 0) <= 0:
        raise ValueError("Enviament d'estat no acceptat")
    cid = valid_channel_id(data.get("channel_id"))
    if not cid:
        raise ValueError("Resposta sense ID de canal")
    return cid


def public_field_labels(cid, read_key=None):
    cid = valid_channel_id(cid)
    if not cid:
        raise ValueError("ID incorrecte")
    params = {"results": 0}
    if read_key:
        params["api_key"] = read_key
    response = requests.get(
        f"https://api.thingspeak.com/channels/{cid}/feeds.json",
        params=params, timeout=8,
    )
    response.raise_for_status()
    channel = response.json().get("channel", {})
    if str(channel.get("id")) != cid:
        raise ValueError("ID incorrecte")
    return {f"field{i}": str(channel.get(f"field{i}") or "")[:100] for i in range(1,9)}


class GatewayApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title(APP_NAME)
        root.geometry("860x570")
        root.resizable(False, False)

        self.cfg = load_config()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.closing = False
        self.paused = False
        self.ser: serial.Serial | None = None
        self.last_raw_response = ""
        self.last_sent_line = ""
        self.last_entry_id = ""
        self.last_received_line = ""
        self.rejected_frames = 0
        self.detected_names = set()
        self.mapping_window = None
        self.actual_channel_id = valid_channel_id(self.cfg.get("verified_channel_id"))
        self.last_attempt = float("-inf")
        self.channel_note = "Identificant el canal automàticament..."
        self.names_lock = threading.Lock()
        self.live_values = {}
        self.live_sent = {}
        self.name_counts = {}
        self.cadence = ReadingCadence()
        self.serial_connected = False
        self.live_wall_times = {}

        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame, text="Micro:bit → ThingSpeak", font=("Segoe UI", 17, "bold")
        ).pack(anchor="w")
        ttk.Label(
            frame,
            text="Pont automàtic USB/Serial → Internet → ThingSpeak",
        ).pack(anchor="w", pady=(2, 16))

        box = ttk.LabelFrame(frame, text="Estat", padding=12)
        box.pack(fill="x")

        self.status_var = tk.StringVar(value="Iniciant...")
        ttk.Label(
            box, textvariable=self.status_var, font=("Segoe UI", 12, "bold")
        ).pack(anchor="w")
        self.detail_var = tk.StringVar(value="Preparant...")
        ttk.Label(
            box, textvariable=self.detail_var, wraplength=500
        ).pack(anchor="w", pady=(8, 0))

        self.cadence_var = tk.StringVar(value="Freqüència de MakeCode: pendent de lectures")
        ttk.Label(frame, textvariable=self.cadence_var, wraplength=800).pack(anchor="w", pady=(8,0))
        live = ttk.LabelFrame(frame, text="Sensors en directe", padding=8)
        live.pack(fill="both", expand=True, pady=(8,0))
        self.live_table = ttk.Treeview(live, columns=("sensor","value","last","next","state"), show="headings", height=5)
        for column,title,width in (("sensor","Sensor / camp",185),("value","Últim valor",85),("last","Última lectura",110),("next","Següent (est.)",110),("state","Estat",245)):
            self.live_table.heading(column,text=title)
            self.live_table.column(column,width=width,anchor="w")
        scroll = ttk.Scrollbar(live, orient="vertical", command=self.live_table.yview)
        self.live_table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        self.live_table.pack(fill="both",expand=True)
        self.root.after(500,self.refresh_live)
        ttk.Button(frame, text="Com desconnectar MakeCode?", command=self.open_guide).pack(anchor="w", pady=(8, 0))
        ttk.Separator(frame).pack(fill="x", pady=10)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x")
        ttk.Button(
            buttons, text="Reinicia pont", command=self.restart_gateway
        ).pack(side="left")
        ttk.Button(
            buttons, text="Canvia API Key", command=self.change_api_key
        ).pack(side="left", padx=8)
        ttk.Button(buttons, text="Emparellament de camps", command=self.change_fields).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Debug", command=self.show_debug).pack(
            side="left"
        )
        ttk.Button(buttons, text="ℹ Quant a", command=self.show_about).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(buttons, text="Surt", command=self.on_close).pack(
            side="right"
        )
        self.pause_button = ttk.Button(buttons, text="Pausa", command=self.toggle_pause)
        self.pause_button.pack(side="left", padx=(8, 0))
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        if not self.cfg.get("api_key"):
            root.after(250, self.first_run_setup)
        else:
            root.after(400, self.start_gateway)

    def refresh_live(self):
        if self.closing:
            return
        mapping = normalize_mapping(self.cfg.get("name_mapping"))
        now = time.monotonic()
        with self.names_lock:
            values = dict(self.live_values)
            sent = dict(self.live_sent)
            walls = dict(self.live_wall_times)
            connected = self.serial_connected
            periods = {name:self.cadence.period(name) for name in mapping.values()}
            late = {name:self.cadence.overdue(name,now) for name in mapping.values()}
        learned = [v for v in periods.values() if v is not None]
        if self.paused:
            cadence_text = "Freqüència de MakeCode: pont pausat"
        elif not connected:
            cadence_text = "Freqüència de MakeCode: esperant connexió USB"
        elif not learned:
            cadence_text = "Freqüència de MakeCode: aprenent (3 lectures per sensor)"
        else:
            interval_text = format_period(min(learned))
            if max(learned)-min(learned)>max(1,min(learned)*0.1):
                interval_text += " – " + format_period(max(learned))
            cadence_text = "Freqüència detectada: " + interval_text
            if len(learned)<len(mapping):
                cadence_text += " · alguns sensors encara en aprenentatge"
            if any(late.values()):
                cadence_text += " · alguna lectura endarrerida"
        self.cadence_var.set(cadence_text)
        rows = []
        for field,name in mapping.items():
            sample = values.get(name)
            period = periods[name]
            state = sample_state(sample,sent.get(name),period,late[name],self.paused,connected)
            wall = walls.get(name)
            last_text = time.strftime("%H:%M:%S",time.localtime(wall)) if wall is not None else "—"
            next_text = time.strftime("%H:%M:%S",time.localtime(wall+period)) if wall is not None and period is not None and connected and not self.paused else "—"
            rows.append((f"Field {field} — {name}", sample[0] if sample else "—",last_text,next_text,state))
        if not rows:
            rows.append(("Sense camps assignats","—","—","—","Obre Emparellament de camps"))
        for item in self.live_table.get_children():
            self.live_table.delete(item)
        for row in rows:
            self.live_table.insert("", "end", values=row)
        self.root.after(750,self.refresh_live)

    def open_guide(self):
        from pathlib import Path
        local = Path(app_dir()) / "guia-webusb.html"
        webbrowser.open(local.as_uri() if local.exists() else GUIDE_URL)

    def first_run_setup(self) -> None:
        key = simpledialog.askstring(
            APP_NAME,
            "Primera configuració.\n\n"
            "Enganxa la Write API Key del teu canal de ThingSpeak:",
            parent=self.root,
        )
        if not key:
            self.ui(
                "Falta configurar ThingSpeak",
                "Prem 'Canvia API Key' per configurar-lo.",
            )
            return

        self.cfg["api_key"] = key.strip()
        self.cfg["interval"] = max(
            DEFAULT_INTERVAL, int(self.cfg.get("interval", DEFAULT_INTERVAL))
        )
        save_config(self.cfg)
        self.ui("Configuració guardada", "Buscant la micro:bit...")
        self.root.after(300, self.start_gateway)

    def change_api_key(self) -> None:
        key = simpledialog.askstring(
            APP_NAME,
            "Nova Write API Key de ThingSpeak:",
            initialvalue=self.cfg.get("api_key", ""),
            parent=self.root,
        )
        if key:
            if key.strip() != self.cfg.get("api_key"):
                self.actual_channel_id = ""
                self.channel_note = "Identificant el canal automàticament..."
                if self.mapping_window is not None and self.mapping_window.winfo_exists():
                    self.mapping_window.destroy()
                for k in ("channel_id","verified_channel_id","field_labels","name_mapping","manual_channel_id","read_api_key"):
                    self.cfg.pop(k,None)
            self.cfg["api_key"] = key.strip()
            save_config(self.cfg)
            messagebox.showinfo(APP_NAME, "API Key guardada.")
            self.restart_gateway()

    def configure_read_channel(self):
        win = tk.Toplevel(self.root)
        win.title("Canal ThingSpeak")
        win.geometry("565x300")
        win.resizable(False,False)
        frm = ttk.Frame(win,padding=16)
        frm.pack(fill="both",expand=True)
        ttk.Label(frm,text="ID del canal (opcional)",font=("Segoe UI",10,"bold")).pack(anchor="w")
        cid_var=tk.StringVar(value=str(self.cfg.get("manual_channel_id") or self.cfg.get("verified_channel_id") or ""))
        ttk.Entry(frm,textvariable=cid_var,width=35).pack(fill="x",pady=(4,9))
        ttk.Label(frm,text="Read API Key (només per a canals privats)").pack(anchor="w")
        read_var=tk.StringVar(value=self.cfg.get("read_api_key",""))
        ttk.Entry(frm,textvariable=read_var,show="*",width=35).pack(fill="x",pady=(4,8))
        ttk.Label(frm,text="L’ID identifica el canal. La clau de lectura permet obtenir els noms privats. La Write API Key continua determinant on s’envien les dades.",wraplength=520).pack(anchor="w")
        note=tk.StringVar()
        ttk.Label(frm,textvariable=note,wraplength=520).pack(anchor="w",pady=6)
        def apply():
            raw=cid_var.get().strip()
            cid=valid_channel_id(raw)
            verified=valid_channel_id(self.cfg.get("verified_channel_id"))
            if raw and not cid:
                note.set("L’ID ha de ser numèric i positiu.")
                return
            if cid and verified and cid!=verified:
                note.set(f"L’ID no coincideix amb el canal d’escriptura ({verified}).")
                return
            if read_var.get().strip() and not (cid or verified):
                note.set("Introdueix l’ID per utilitzar la clau de lectura.")
                return
            previous=valid_channel_id(self.cfg.get("manual_channel_id") or self.cfg.get("channel_id"))
            if cid and previous and cid!=previous:
                self.cfg.pop("field_labels",None)
                self.cfg.pop("name_mapping",None)
                if self.mapping_window is not None and self.mapping_window.winfo_exists():
                    self.mapping_window.destroy()
            self.cfg["manual_channel_id"]=cid
            self.cfg["read_api_key"]=read_var.get().strip()
            try:
                save_config(self.cfg)
            except OSError:
                note.set("No s’ha pogut desar la configuració.")
                return
            win.destroy()
            self.restart_gateway()
        row=ttk.Frame(frm)
        row.pack(fill="x",side="bottom")
        ttk.Button(row,text="Desa i actualitza camps",command=apply).pack(side="right")
        ttk.Button(row,text="Cancel·la",command=win.destroy).pack(side="right",padx=8)
        win.transient(self.root)
        win.grab_set()

    def change_fields(self) -> None:
        if self.mapping_window is not None and self.mapping_window.winfo_exists():
            self.mapping_window.lift()
            return
        win = tk.Toplevel(self.root)
        self.mapping_window = win
        win.title("Emparellament de camps")
        win.geometry("680x545")
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=16)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Emparellament de camps", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        info = tk.StringVar(value="Esperant noms de la micro:bit...")
        ttk.Label(frm, textvariable=info, wraplength=610).pack(anchor="w", pady=(5, 8))
        channel_info = tk.StringVar(value=self.channel_note)
        ttk.Label(frm, textvariable=channel_info, wraplength=620).pack(anchor="w", pady=(0,8))
        ttk.Button(frm, text="Canal privat / ID manual...", command=self.configure_read_channel).pack(anchor="w", pady=(0,8))
        labels = [tk.StringVar(value=f"Field {i}") for i in range(1,9)]
        names = normalize_mapping(self.cfg.get("name_mapping"))
        vars_ = [tk.StringVar(value=names.get(str(i), "")) for i in range(1,9)]
        note = tk.StringVar(value="Els canvis es desen automàticament.")
        def update_labels(data):
            for i, label in enumerate(labels, 1):
                name = data.get(f"field{i}", "")
                label.set(f"Field {i} — {name}" if name else f"Field {i}")
        update_labels(self.cfg.get("field_labels") or {})
        table = ttk.Frame(frm)
        table.pack(fill="x")
        ttk.Label(table,text="Camp de ThingSpeak",font=("Segoe UI",10,"bold")).grid(row=0,column=0,sticky="w",pady=(0,5))
        ttk.Label(table,text="Sensor micro:bit",font=("Segoe UI",10,"bold")).grid(row=0,column=1,sticky="w",pady=(0,5))
        combos = []
        table.columnconfigure(0,weight=1)
        table.columnconfigure(1,weight=1)
        for i,var in enumerate(vars_):
            ttk.Label(table,textvariable=labels[i],wraplength=275).grid(row=i+1,column=0,sticky="w",pady=4)
            combo=ttk.Combobox(table,textvariable=var,state="readonly",width=28)
            combo.grid(row=i+1,column=1,sticky="ew",pady=4)
            combos.append(combo)
        ttk.Label(frm,textvariable=note,wraplength=610).pack(anchor="w",pady=10)
        saving = False
        def save(index):
            nonlocal saving
            if saving: return
            saving = True
            chosen = vars_[index].get()
            if chosen:
                for j,v in enumerate(vars_):
                    if j != index and v.get() == chosen:
                        v.set("")
            saving = False
            self.cfg["name_mapping"]={str(i):v.get() for i,v in enumerate(vars_,1) if v.get()}
            try:
                save_config(self.cfg)
                note.set("Emparellament desat automàticament.")
            except OSError:
                note.set("No s'ha pogut desar l'emparellament.")
        for i,v in enumerate(vars_):
            v.trace_add("write",lambda *args, index=i: save(index))
        def refresh():
            if not win.winfo_exists(): return
            channel_info.set(self.channel_note)
            update_labels(self.cfg.get("field_labels") or {})
            with self.names_lock:
                detected=sorted(self.detected_names)
            info.set(f"{len(detected)} sensors detectats: "+", ".join(detected) if detected else "Esperant lectures amb nom (serial.writeValue).")
            for var,combo in zip(vars_,combos):
                options=sorted(set(detected)|({var.get()} if var.get() else set()))
                combo.configure(values=["",*options])
            win.after(700,refresh)
        refresh()
        ttk.Button(frm,text="Tanca",command=win.destroy).pack(anchor="e")

    def show_about(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Quant a")
        win.geometry("650x425")
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=18)
        frm.pack(fill="both", expand=True)
        top = ttk.Frame(frm)
        top.pack(fill="x")

        # L'EXE incorporava un logotip institucional com a dades PNG.
        # Aquest fitxer reconstruït utilitza la icona original del projecte.
        resource_root = getattr(sys, "_MEIPASS", app_dir())
        icon_path = os.path.join(resource_root, "assets", "app_icon.png")
        if os.path.isfile(icon_path):
            try:
                img = tk.PhotoImage(file=icon_path)
                img = img.subsample(4, 4)
                label = ttk.Label(top, image=img)
                label.image = img
                label.pack(side="left", padx=(0, 15))
            except tk.TclError:
                pass

        ttk.Label(
            top,
            text="Connector Microbit-ThingSpeak-Serial",
            font=("Segoe UI", 15, "bold"),
        ).pack(anchor="w")
        info = ttk.Frame(frm)
        info.pack(fill="both", expand=True, pady=(20, 0))
        for text in (
            f"Projecte: {PROJECT_NAME}",
            f"Desenvolupador del connector: {AUTHOR}",
            f"Programa: {PROGRAM_NAME}",
            f"Copyright: {COPYRIGHT_NOTICE}",
            f"Llicència del programari: {LICENSE_NAME}",
            "Materials educatius: CC BY-NC-SA 4.0",
            f"Versió: {APP_VERSION}",
        ):
            ttk.Label(info, text=text, wraplength=600).pack(anchor="w", pady=3)

        actions = ttk.Frame(frm)
        actions.pack(fill="x", side="bottom")
        ttk.Button(
            actions,
            text="Obre la llicència",
            command=lambda: webbrowser.open(LICENSE_URL),
        ).pack(side="left")
        ttk.Button(actions, text="Tanca", command=win.destroy).pack(
            side="right"
        )

    def show_debug(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Debug")
        win.geometry("700x420")
        frm = ttk.Frame(win, padding=18)
        frm.pack(fill="both", expand=True)
        ttk.Label(
            frm, text="Informació tècnica per a diagnosi i demostracions."
        ).pack(anchor="w", pady=(0, 12))
        info = tk.Text(frm, wrap="word")
        info.pack(fill="both", expand=True)
        port_text = (
            getattr(self.ser, "port", "No connectat")
            if self.ser and self.ser.is_open
            else "No connectat"
        )
        technical_text = (
            f"Port sèrie: {port_text}\n"
            f"Baud rate: {BAUD}\n"
            f"Interval mínim: {self.cfg.get('interval', DEFAULT_INTERVAL)} s"
            "\n\nÚltima línia rebuda:\n"
            f"{self.last_received_line or '(cap)'}"
            f"\nTrames rebutjades: {self.rejected_frames}\n"
            f"\n{WEBUSB_HINT}\n"
            f"Última línia enviada: {self.last_sent_line or '(cap)'}"
            "\n\nÚltim entry_id:\n"
            f"{self.last_entry_id or '(cap)'}"
            "\n\nResposta completa de ThingSpeak (JSON):\n"
            f"{self.last_raw_response or '(encara no hi ha resposta)'}"
        )
        info.insert("1.0", technical_text)
        info.configure(state="disabled")
        ttk.Button(frm, text="Tanca", command=win.destroy).pack(
            anchor="e", pady=(12, 0)
        )

    def ui(self, status: str | None = None, detail: str | None = None) -> None:
        def apply() -> None:
            if status is not None:
                self.status_var.set(status)
            if detail is not None:
                self.detail_var.set(detail)

        if not self.closing:
            try:
                self.root.after(0, apply)
            except (RuntimeError, tk.TclError):
                pass

    def toggle_pause(self):
        if not self.paused:
            self.paused = True
            self.pause_button.configure(text="Pausant...", state="disabled")
            self.stop_gateway()
            self._pause_when_stopped()
        else:
            self.paused = False
            self.pause_button.configure(text="Pausa", state="normal")
            self.start_gateway()

    def _pause_when_stopped(self):
        if self.closing:
            return
        if self.worker and self.worker.is_alive():
            self.root.after(150, self._pause_when_stopped)
        else:
            self.pause_button.configure(text="Reprèn", state="normal")
            self.ui("Pausat", "Port alliberat. Ja pots programar amb MakeCode.")

    def restart_gateway(self) -> None:
        if self.paused:
            return
        self.stop_gateway()
        self.root.after(500, self._restart_when_stopped)

    def _restart_when_stopped(self) -> None:
        if self.closing:
            return
        if self.worker and self.worker.is_alive():
            self.root.after(250, self._restart_when_stopped)
        else:
            self.start_gateway()

    def start_gateway(self) -> None:
        if self.paused or self.closing:
            return
        if self.worker and self.worker.is_alive():
            return
        if not self.cfg.get("api_key"):
            self.first_run_setup()
            return
        self.stop_event.clear()
        self.worker = threading.Thread(target=self.run_gateway, daemon=True)
        self.worker.start()

    def stop_gateway(self) -> None:
        self.stop_event.set()
        try:
            if self.ser and self.ser.is_open:
                self.ser.close()
        except Exception:
            pass

    def _remember_channel(self, key, cid):
        if self.cfg.get("api_key") != key:
            return False
        previous = valid_channel_id(self.cfg.get("channel_id"))
        if previous and previous != cid:
            self.cfg.pop("field_labels", None)
            self.cfg.pop("name_mapping", None)
            if self.mapping_window is not None:
                self.root.after(0, self.mapping_window.destroy)
        self.cfg["channel_id"] = cid
        self.cfg["verified_channel_id"] = cid
        self.actual_channel_id = cid
        try:
            save_config(self.cfg)
        except OSError:
            self.channel_note = "Canal identificat; no s'ha pogut desar la configuració."
        return True

    def _read_labels(self, key, cid):
        try:
            read_key = self.cfg.get("read_api_key")
            labels = public_field_labels(cid, read_key) if read_key else public_field_labels(cid)
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            if self.cfg.get("api_key") == key:
                self.channel_note = (f"Canal {cid} · noms dels camps desats." if any((self.cfg.get("field_labels") or {}).values()) else f"Canal {cid}: camps no accessibles. Assigna Field 1–8.")
            return
        if self.cfg.get("api_key") != key:
            return
        self.cfg["field_labels"] = labels
        self.channel_note = f"Canal ThingSpeak {cid} · camps carregats automàticament."
        try:
            save_config(self.cfg)
        except OSError:
            self.channel_note = f"Canal {cid} · camps carregats, però no s'han pogut desar."

    def _initialize_channel(self, interval):
        key = self.cfg.get("api_key", "")
        cid = valid_channel_id(self.cfg.get("verified_channel_id"))
        if not key:
            return
        manual = valid_channel_id(self.cfg.get("manual_channel_id"))
        if not cid:
            self.channel_note = "Identificant el canal automàticament..."
            self.ui("Configurant ThingSpeak", "Identificant el canal amb la Write API Key.")
            remaining = interval - (time.monotonic() - self.last_attempt)
            if remaining > 0 and self.stop_event.wait(remaining):
                return
            if self.stop_event.is_set() or self.cfg.get("api_key") != key:
                return
            self.last_attempt = time.monotonic()
            try:
                cid = identify_channel(key)
            except (requests.RequestException, ValueError, TypeError, AttributeError):
                if self.cfg.get("api_key") == key:
                    self.channel_note = "No s'ha pogut identificar el canal. Revisa la clau o reinicia el pont."
                return
            if not self._remember_channel(key, cid):
                return
        self.actual_channel_id = cid
        if manual and manual != cid:
            self.cfg.pop("manual_channel_id",None)
            self.cfg.pop("read_api_key",None)
            self.cfg.pop("field_labels",None)
            self.cfg.pop("name_mapping",None)
            self.channel_note = f"ID manual incorrecte. El canal d’escriptura és {cid}. Torna a assignar els camps."
            try:
                save_config(self.cfg)
            except OSError:
                pass
            if self.mapping_window is not None:
                self.root.after(0,self.mapping_window.destroy)
            return
        if not self.stop_event.is_set():
            self._read_labels(key, cid)

    def run_gateway(self) -> None:
        if not hasattr(self, "last_attempt"):
            self.last_attempt = float("-inf")
        try:
            interval = max(DEFAULT_INTERVAL, int(self.cfg.get("interval", DEFAULT_INTERVAL)))
        except (ValueError, TypeError):
            interval = DEFAULT_INTERVAL
        self._initialize_channel(interval)
        self.rejected_frames = 0
        self.last_received_line = ""
        while not self.stop_event.is_set():
            self.ui("Buscant micro:bit...", "Connecta-la per USB.")
            try:
                port = find_microbit_port()
                if not port:
                    self.stop_event.wait(RETRY_DELAY)
                    continue
                self.ser = serial.Serial(port, BAUD, timeout=1)
                self.ser.reset_input_buffer()
                reader = FrameReader()
                batch = PartialBatch(freshness=max(30, 2*interval))
                if hasattr(self,"names_lock"):
                    with self.names_lock:
                        self.live_values.clear()
                        self.live_sent.clear()
                        self.name_counts.clear()
                        self.detected_names.clear()
                        self.cadence.reset()
                        self.live_wall_times.clear()
                        self.serial_connected = True
                self.ui("Connectat", f"Micro:bit a {port}. Esperant dades...")
                while not self.stop_event.is_set():
                    raw = self.ser.readline(MAX_LINE + 1)
                    now = time.monotonic()
                    frames, dropped = reader.feed(raw, now)
                    self.rejected_frames += dropped
                    if dropped:
                        self.ui("Trama incompleta descartada", "Esperant la següent lectura.")
                    batch.configure(self.cfg.get("name_mapping", {}))
                    for frame in frames:
                        named = parse_named(frame)
                        if not named:
                            self.rejected_frames += 1
                            try:
                                parse_frame(frame)
                            except ValueError:
                                pass
                            else:
                                self.ui("Format CSV detectat", "Aquesta versió utilitza serial.writeValue(nom, valor).")
                            continue
                        name,value = named
                        self.last_received_line = f"{name}:{value}"
                        if hasattr(self,"names_lock"):
                            with self.names_lock:
                                # Keep an assigned or channel name immediately; require two
                                # occurrences for new names to limit one-off corruption.
                                known = name in batch.mapping.values() or name in (self.cfg.get("field_labels") or {}).values()
                                if name in self.name_counts or len(self.name_counts) < 128:
                                    self.name_counts[name] = self.name_counts.get(name,0)+1
                                if known or self.name_counts.get(name,0)>=2:
                                    if len(self.detected_names)<64 or known:
                                        self.detected_names.add(name)
                                if name in batch.mapping.values():
                                    self.live_values[name] = (value,now)
                                    self.live_wall_times[name] = time.time()
                                    self.cadence.observe(name,now)
                        batch.ingest(name,value,now)
                    if frames and not batch.mapping:
                        self.ui("Sensors detectats", "Obre Emparellament de camps i assigna els sensors.")
                    fields = batch.ready(now,self.last_attempt,interval)
                    if fields:
                        self.last_attempt = now
                        key = self.cfg["api_key"]
                        payload = {"api_key":key, **fields}
                        submitted = {batch.mapping[k]:batch.pending[batch.mapping[k]][1] for k in batch.mapping if "field"+k in fields}
                        line = ", ".join(f"{batch.mapping[k]}:{fields['field'+k]}" for k in batch.mapping if "field"+k in fields)
                        batch.clear()
                        try:
                            response = requests.post(
                                "https://api.thingspeak.com/update.json",
                                data=payload, timeout=10,
                            )
                            response_text = response.text.strip()
                            self.last_raw_response = response_text
                            try:
                                entry_id = int(response.json().get("entry_id", 0))
                            except (ValueError, TypeError, AttributeError):
                                entry_id = 0
                            if response.ok and entry_id > 0:
                                try:
                                    actual_channel = str(response.json().get("channel_id") or "")
                                except (ValueError, TypeError, AttributeError):
                                    actual_channel = ""
                                if re.fullmatch(r"[1-9][0-9]{0,11}",actual_channel):
                                    if not self.cfg.get("verified_channel_id") and self._remember_channel(key, actual_channel):
                                        self._read_labels(key, actual_channel)
                                    self.actual_channel_id = actual_channel
                                if hasattr(self,"names_lock"):
                                    with self.names_lock:
                                        self.live_sent.update(submitted)
                                self.last_sent_line = line
                                self.last_entry_id = str(entry_id)
                                self.ui("Enviant a ThingSpeak",
                                        f"Últim enviament ({len(fields)}/{len(batch.mapping)} sensors): {line} · Entrada {entry_id}")
                            else:
                                self.ui("ThingSpeak ha rebutjat l'enviament",
                                        "Revisa Internet o la Write API Key.")
                        except requests.RequestException:
                            self.ui("Sense connexió amb ThingSpeak", "Comprova la connexió a Internet.")
            except (serial.SerialException, OSError):
                if not self.stop_event.is_set():
                    self.ui("Port ocupat o micro:bit desconnectada",
                            "Reconnexió automàtica...")
            finally:
                try:
                    if self.ser and self.ser.is_open:
                        self.ser.close()
                except Exception:
                    pass
                self.ser = None
                if hasattr(self,"names_lock"):
                    with self.names_lock:
                        self.serial_connected = False
            self.stop_event.wait(RETRY_DELAY)

    @staticmethod
    def is_number(text: str) -> bool:
        return is_numeric(text)

    def on_close(self) -> None:
        self.closing = True
        self.stop_gateway()
        self.root.destroy()


if __name__ == "__main__":
    mutex = None
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        mutex = kernel.CreateMutexW(None, False, "Local\\MeteoescolesConnector515")
        if mutex and ctypes.get_last_error() == 183:
            kernel.CloseHandle(mutex)
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(APP_NAME, "El connector ja està obert.", parent=root)
            root.destroy()
            sys.exit(0)
    try:
        root = tk.Tk()
        GatewayApp(root)
        root.mainloop()
    finally:
        if mutex:
            kernel.CloseHandle(mutex)
