#!/usr/bin/env python3
"""Fond d'écran animé : la Terre et les satellites en temps réel.

Superviseur : lance un moteur de rendu OpenGL (renderer.py) par écran,
les relance s'ils s'arrêtent, suit les branchements d'écrans, met
l'animation en pause quand la session est verrouillée et rafraîchit les
orbites (TLE CelesTrak) au plus toutes les 12 h, ainsi que les séismes
de la semaine (USGS, repli EMSC) et les aurores (NOAA) toutes les 10 min,
la carte réelle des nuages toutes les heures et les avions en vol toutes les
15 min (OpenSky, repli adsb.lol puis adsb.fi).

Usage :
    earth_wallpaper.py            démarre (une seule instance à la fois)
    earth_wallpaper.py --stop     arrête l'instance en cours
    earth_wallpaper.py --fps 30   change le nombre d'images par seconde (défaut 10)
    earth_wallpaper.py --gpu nvidia   rendu sur la carte NVIDIA (PRIME offload)
    earth_wallpaper.py --no-tour      écran principal sans la visite des capitales
"""

import argparse
import fcntl
import gzip
import json
import logging
import math
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

import glfw

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
TLE_FILE = DATA / "active.tle"
ATTEMPT_FILE = DATA / ".last_attempt"
RENDERER = ROOT / "renderer.py"
RUNTIME = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp"))
PID_FILE = RUNTIME / "earth-wallpaper.pid"

CELESTRAK = "https://celestrak.org/NORAD/elements/gp.php?GROUP={}&FORMAT=tle"
USER_AGENT = "earth-wallpaper/1.0"
TLE_MAX_AGE = 12 * 3600       # âge au-delà duquel on retélécharge
RETRY_DELAY = 2 * 3600        # CelesTrak n'actualise ses données que toutes les 2 h
# Repli si GROUP=active est refusé et qu'aucun cache n'existe encore.
FALLBACK_GROUPS = [
    "stations", "starlink", "oneweb", "kuiper", "gnss", "geo", "weather",
    "science", "iridium-NEXT", "globalstar", "orbcomm", "planet", "spire",
    "amateur", "cubesat", "other-comm", "resource",
]

# L'écran principal reçoit la vue « hero » (Terre + légende) ; les autres
# reçoivent ces vues dans l'ordre de gauche à droite.
SECONDARY_VIEWS = ["wide", "limb"]

# Variables d'environnement pour choisir la carte graphique du rendu.
GPU_ENV = {
    "intel": {},
    "nvidia": {"__NV_PRIME_RENDER_OFFLOAD": "1", "__GLX_VENDOR_LIBRARY_NAME": "nvidia"},
}

log = logging.getLogger("earth-wallpaper")


def prime_mode() -> str:
    """Mode PRIME du système (nvidia, on-demand, intel), ou "" si inconnu."""
    try:
        out = subprocess.run(["prime-select", "query"], capture_output=True, text=True, timeout=5)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gpu_env(gpu: str) -> dict:
    """Variables d'environnement pour rendre sur la carte demandée.

    L'offload NVIDIA ne sert qu'en mode On-Demand. En mode NVIDIA (Performance),
    la NVIDIA dessine déjà le bureau, et ces variables empêchent l'image
    d'arriver au compositeur : l'animation devient invisible.
    """
    if gpu == "nvidia" and prime_mode() == "nvidia":
        log.info("mode PRIME nvidia : rendu natif sur la NVIDIA, sans offload")
        return {}
    return GPU_ENV[gpu]


# --------------------------------------------------------------------------
# Données TLE
# --------------------------------------------------------------------------
def _download(group: str) -> str:
    req = urllib.request.Request(CELESTRAK.format(group), headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        text = resp.read().decode("utf-8", "replace")
    if "\n1 " not in text and not text.startswith("1 "):
        raise ValueError(f"réponse inattendue pour {group}: {text[:120]!r}")
    return text


def _parse_tle(text: str) -> dict:
    """Renvoie {norad_id: (nom, ligne1, ligne2)}."""
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    out = {}
    for i in range(1, len(lines)):
        if lines[i].startswith("2 ") and lines[i - 1].startswith("1 "):
            prev = lines[i - 2] if i >= 2 else ""
            name = "" if prev.startswith(("1 ", "2 ")) else prev.strip()
            out[lines[i - 1][2:7].strip()] = (name, lines[i - 1], lines[i])
    return out


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def update_tle() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    now = time.time()
    if TLE_FILE.exists() and now - TLE_FILE.stat().st_mtime < TLE_MAX_AGE:
        return
    if ATTEMPT_FILE.exists() and now - ATTEMPT_FILE.stat().st_mtime < RETRY_DELAY:
        return
    ATTEMPT_FILE.touch()
    try:
        text = _download("active")
        _write_atomic(TLE_FILE, text)
        log.info("TLE mis à jour : %d satellites", len(_parse_tle(text)))
        return
    except Exception as exc:  # noqa: BLE001
        log.warning("GROUP=active indisponible : %s", exc)
    if TLE_FILE.exists():
        return  # on garde le cache existant
    merged = {}
    for group in FALLBACK_GROUPS:
        try:
            merged.update(_parse_tle(_download(group)))
        except Exception as exc:  # noqa: BLE001
            log.warning("groupe %s ignoré : %s", group, exc)
    if merged:
        body = "\n".join(f"{n}\n{l1}\n{l2}" for n, l1, l2 in merged.values()) + "\n"
        _write_atomic(TLE_FILE, body)
        # Daté de 13 h : sera remplacé par GROUP=active dès que CelesTrak l'autorise.
        old = now - TLE_MAX_AGE - 3600
        os.utime(TLE_FILE, (old, old))
        log.info("TLE de repli : %d satellites", len(merged))


def tle_loop() -> None:
    while True:
        try:
            update_tle()
        except Exception:  # noqa: BLE001
            log.exception("échec de la mise à jour des TLE")
        time.sleep(1800)


# --------------------------------------------------------------------------
# Séismes (USGS, repli EMSC ; le service d'événements d'IRIS a été fermé)
# --------------------------------------------------------------------------
QUAKE_FILE = DATA / "quakes.json"
USGS_FEED = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson"
EMSC_QUERY = ("https://www.seismicportal.eu/fdsnws/event/1/query?format=json"
              "&minmag=2.5&limit=3000&start={}")
QUAKE_PERIOD = 600            # le flux USGS est mis à jour chaque minute


def _get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return json.loads(body)


def _region(place: str) -> str:
    """« 54 km S of Adak, Alaska » -> « Alaska »."""
    place = (place or "").strip()
    if ", " in place:
        return place.rsplit(", ", 1)[1]
    if " of " in place:
        return place.split(" of ", 1)[1]
    return place


def _usgs() -> list:
    out = []
    for f in _get_json(USGS_FEED)["features"]:
        p, (lon, lat, depth) = f["properties"], f["geometry"]["coordinates"][:3]
        if p.get("mag") is None or p.get("type") != "earthquake":
            continue
        out.append([f["id"], p["time"] / 1000, lat, lon, depth, p["mag"], _region(p.get("place"))])
    return out


def _emsc() -> list:
    start = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 7 * 86400))
    out = []
    for f in _get_json(EMSC_QUERY.format(start))["features"]:
        p = f["properties"]
        if p.get("mag") is None or p.get("evtype", "ke") not in ("ke", ""):
            continue
        t = datetime.fromisoformat(p["time"].replace("Z", "+00:00")).timestamp()
        out.append([f["id"], t, p["lat"], p["lon"], p.get("depth") or 0, p["mag"],
                    (p.get("flynn_region") or "").title()])
    return out


def update_quakes() -> None:
    for name, fetch in (("USGS", _usgs), ("EMSC", _emsc)):
        try:
            events = fetch()
        except Exception as exc:  # noqa: BLE001
            log.warning("séismes %s indisponibles : %s", name, exc)
            continue
        DATA.mkdir(parents=True, exist_ok=True)
        _write_atomic(QUAKE_FILE, json.dumps({"source": name, "updated": time.time(), "events": events}))
        return


# --------------------------------------------------------------------------
# Aurores (NOAA SWPC, modèle OVATION) et nuages réels
# --------------------------------------------------------------------------
AURORA_PNG = DATA / "aurora.png"
AURORA_META = DATA / "aurora.json"
OVATION = "https://services.swpc.noaa.gov/json/ovation_aurora_latest.json"
KP_INDEX = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json"
CLOUD_FILE = DATA / "clouds.jpg"
CLOUD_ETAG = DATA / ".clouds_etag"
# Carte mondiale assemblée à partir des satellites géostationnaires (EUMETSAT,
# NOAA, JMA), projection équirectangulaire, mise à jour toutes les 3 h environ.
CLOUD_URL = "https://clouds.matteason.co.uk/images/4096x2048/clouds.jpg"
CLOUD_CHECK = 3600
CLOUD_MAX_STREAKS = 0.1     # part de traînées au-delà de laquelle la carte est refusée


def _write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def update_aurora() -> None:
    """Grille OVATION 360×181 (probabilité d'aurore 0–100 %) -> data/aurora.png."""
    import io

    import numpy as np
    from PIL import Image
    try:
        d = _get_json(OVATION)
    except Exception as exc:  # noqa: BLE001
        log.warning("aurores indisponibles : %s", exc)
        return
    grid = np.zeros((181, 360), dtype="f4")
    c = np.array(d["coordinates"], dtype="f4")
    grid[(c[:, 1] + 90).astype(int), c[:, 0].astype(int) % 360] = c[:, 2]
    buf = io.BytesIO()
    # ligne 0 = latitude -90, colonne 0 = longitude 0 ; 0–100 % -> 0–255
    Image.fromarray(np.clip(grid * 2.55, 0, 255).astype("u1"), "L").save(buf, "PNG")
    kp = None
    try:
        kp = float(_get_json(KP_INDEX)[-1]["Kp"])
    except Exception as exc:  # noqa: BLE001
        log.warning("indice Kp indisponible : %s", exc)
    DATA.mkdir(parents=True, exist_ok=True)
    _write_bytes(AURORA_PNG, buf.getvalue())
    _write_atomic(AURORA_META, json.dumps({"forecast": d.get("Forecast Time"), "kp": kp,
                                           "max": float(grid.max())}))


def cloud_streaks(data: bytes) -> float:
    """Part de la carte (±45° de latitude) faite de traînées horizontales.

    Quand un satellite géostationnaire manque à la source (EUMETSAT), sa zone
    est comblée en étirant les bords : du relief vertical, aucun relief
    horizontal. Une carte complète donne 0, une carte réduite à Meteosat ~0,4.
    """
    import io

    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(io.BytesIO(data)).convert("L").resize((1024, 512), Image.BILINEAR), dtype="f4")
    band = a[128:384]
    dx = np.abs(np.diff(band, axis=1))[:224, :992]   # relief horizontal et vertical,
    dy = np.abs(np.diff(band, axis=0))[:224, :992]   # moyennés par blocs de 32 x 32
    dx = dx.reshape(7, 32, 31, 32).mean((1, 3))
    dy = dy.reshape(7, 32, 31, 32).mean((1, 3))
    return float(((dx < 0.25 * dy) & (dy > 1)).mean())


def update_clouds() -> None:
    # .clouds_etag est daté de la dernière vérification ; clouds.jpg ne change
    # que si l'image change (les moteurs de rendu la rechargent à ce moment-là).
    if (CLOUD_FILE.exists() and CLOUD_ETAG.exists()
            and time.time() - CLOUD_ETAG.stat().st_mtime < CLOUD_CHECK):
        return
    headers = {"User-Agent": USER_AGENT}
    if CLOUD_FILE.exists() and CLOUD_ETAG.exists():
        headers["If-None-Match"] = CLOUD_ETAG.read_text().strip()
    try:
        with urllib.request.urlopen(urllib.request.Request(CLOUD_URL, headers=headers), timeout=120) as resp:
            data, etag = resp.read(), resp.headers.get("ETag", "")
    except urllib.error.HTTPError as exc:
        if exc.code == 304:                      # inchangée : on note la vérification
            os.utime(CLOUD_ETAG)
        else:
            log.warning("nuages indisponibles : %s", exc)
        return
    except Exception as exc:  # noqa: BLE001
        log.warning("nuages indisponibles : %s", exc)
        return
    if not data.startswith(b"\xff\xd8"):
        log.warning("nuages : réponse inattendue (%d octets)", len(data))
        return
    DATA.mkdir(parents=True, exist_ok=True)
    try:
        streaks = cloud_streaks(data)
    except Exception as exc:  # noqa: BLE001
        log.warning("nuages : image illisible : %s", exc)
        return
    if streaks > CLOUD_MAX_STREAKS and CLOUD_FILE.exists():
        # On note l'ETag pour ne pas la retélécharger : la suivante sera de nouveau vérifiée.
        CLOUD_ETAG.write_text(etag)
        log.warning("nuages : carte incomplète à la source (%.0f %% de traînées), "
                    "on garde la précédente", streaks * 100)
        return
    _write_bytes(CLOUD_FILE, data)
    CLOUD_ETAG.write_text(etag)
    log.info("nuages mis à jour (%d Ko)", len(data) // 1024)


def live_loop() -> None:
    """Données en direct : séismes et aurores toutes les 10 min, nuages toutes les heures."""
    while True:
        for update in (update_quakes, update_aurora, update_clouds):
            try:
                update()
            except Exception:  # noqa: BLE001
                log.exception("échec de %s", update.__name__)
        time.sleep(QUAKE_PERIOD)


# --------------------------------------------------------------------------
# Avions (OpenSky, repli adsb.lol puis adsb.fi par zones)
# --------------------------------------------------------------------------
PLANE_FILE = DATA / "planes.json"
PLANE_PERIOD = 900            # sans compte, OpenSky accorde ~100 requêtes mondiales par jour
OPENSKY = "https://opensky-network.org/api/states/all"
# Secours : ces API ne répondent que dans un rayon de 250 milles nautiques (463 km)
# autour d'un point, à raison d'une requête par seconde. On ne couvre donc que
# les régions où le trafic et les récepteurs sont denses.
ZONE_APIS = [
    ("adsb.lol", "https://api.adsb.lol/v2/point/{lat}/{lon}/250"),
    ("adsb.fi", "https://opendata.adsb.fi/api/v2/lat/{lat}/lon/{lon}/dist/250"),
]
ZONE_REGIONS = [(36.0, 66.0, -12.0, 36.0),      # Europe : lat min, lat max, lon min, lon max
                (25.0, 50.0, -125.0, -66.0)]    # Amérique du Nord
ZONE_SPACING_KM = 720
FEET, KNOT = 0.3048, 0.514444

_opensky_blocked_until = 0.0


def plane_zones() -> list:
    zones = []
    for lat0, lat1, lon0, lon1 in ZONE_REGIONS:
        lat = lat0
        while lat <= lat1 + 1e-6:
            step = ZONE_SPACING_KM / (111.2 * max(math.cos(math.radians(lat)), 0.2))
            n = max(1, round((lon1 - lon0) / step))
            for i in range(n + 1):
                zones.append((round(lat, 2), round(lon0 + (lon1 - lon0) * i / n, 2)))
            lat += ZONE_SPACING_KM / 111.2
    return zones


def _opensky() -> list:
    global _opensky_blocked_until
    if time.time() < _opensky_blocked_until:
        raise RuntimeError("quota OpenSky épuisé, nouvel essai plus tard")
    req = urllib.request.Request(OPENSKY, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            d = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            wait = float(exc.headers.get("X-Rate-Limit-Retry-After-Seconds") or 3600)
            _opensky_blocked_until = time.time() + wait
        raise
    out, now = [], d.get("time") or time.time()
    for st in d.get("states") or []:
        lon, lat, alt, ground, speed, track = st[5], st[6], st[7] or st[13], st[8], st[9], st[10]
        if ground or lat is None or lon is None:
            continue
        t = st[3] or st[4] or now
        out.append([round(lat, 4), round(lon, 4), round(alt or 0), round(track or 0), round(speed or 0), int(t),
                    st[0] or "", (st[1] or "").strip(), ""])
    return out


def _zones(url: str) -> list:
    planes, failures, zones = {}, 0, plane_zones()
    for lat, lon in zones:
        try:
            try:
                d = _get_json(url.format(lat=lat, lon=lon))
            except urllib.error.HTTPError as exc:
                if exc.code != 429:             # trop de requêtes : on patiente puis on réessaie une fois
                    raise
                time.sleep(min(float(exc.headers.get("Retry-After") or 10), 60))
                d = _get_json(url.format(lat=lat, lon=lon))
        except Exception:  # noqa: BLE001
            failures += 1
            if failures > len(zones) // 3:
                raise
            continue
        finally:
            time.sleep(1.1)                     # 1 requête par seconde au maximum
        now = d.get("now") or time.time()
        if now > 1e11:                          # adsb.lol : millisecondes ; adsb.fi : secondes
            now /= 1000
        for a in d.get("ac") or d.get("aircraft") or []:
            alt = a.get("alt_geom", a.get("alt_baro"))
            if a.get("lat") is None or alt in (None, "ground") or a.get("alt_baro") == "ground":
                continue
            planes[a.get("hex")] = [round(a["lat"], 4), round(a["lon"], 4), round(alt * FEET),
                                    round(a.get("track") or a.get("true_heading") or 0),
                                    round((a.get("gs") or 0) * KNOT), int(now - (a.get("seen_pos") or 0)),
                                    (a.get("hex") or "").lstrip("~"), (a.get("flight") or "").strip(), a.get("t") or ""]
    return list(planes.values())


def update_planes() -> None:
    if PLANE_FILE.exists() and time.time() - PLANE_FILE.stat().st_mtime < PLANE_PERIOD - 30:
        return                                  # relance du superviseur : on garde l'instantané récent
    sources = [("OpenSky", _opensky)] + [(name, lambda u=url: _zones(u)) for name, url in ZONE_APIS]
    for name, fetch in sources:
        try:
            planes = fetch()
        except Exception as exc:  # noqa: BLE001
            log.warning("avions %s indisponibles : %s", name, exc)
            continue
        if not planes:
            log.warning("avions %s : réponse vide", name)
            continue
        DATA.mkdir(parents=True, exist_ok=True)
        # positions (nombres) d'un côté, identité (adresse OACI, indicatif, type) de l'autre
        _write_atomic(PLANE_FILE, json.dumps({"source": name, "updated": time.time(),
                                              "planes": [r[:6] for r in planes],
                                              "ids": [r[6:] for r in planes]},
                                             separators=(",", ":"), ensure_ascii=False))
        log.info("avions mis à jour (%s) : %d en vol", name, len(planes))
        return
    log.warning("aucune source d'avions disponible : le dernier instantané est conservé")


def plane_loop() -> None:
    while True:
        try:
            update_planes()
        except Exception:  # noqa: BLE001
            log.exception("échec de la mise à jour des avions")
        time.sleep(60)          # update_planes() ne télécharge que toutes les 15 min


# --------------------------------------------------------------------------
# Verrouillage de session (pause de l'animation)
# --------------------------------------------------------------------------
class ScreenSaver:
    def __init__(self):
        self.proxy = None
        try:
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio
            self.proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES, None,
                "org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver", None)
        except Exception as exc:  # noqa: BLE001
            log.info("pas de suivi du verrouillage : %s", exc)

    def active(self) -> bool:
        if not self.proxy:
            return False
        try:
            return bool(self.proxy.call_sync("GetActive", None, 0, 1000, None).unpack()[0])
        except Exception:  # noqa: BLE001
            return False


# --------------------------------------------------------------------------
# Supervision des moteurs de rendu
# --------------------------------------------------------------------------
class Supervisor:
    def __init__(self, fps: float, gpu: str, stats: bool = False, tour: bool = True):
        self.fps = fps
        self.stats = stats
        self.tour = tour
        self.env = {**os.environ, **gpu_env(gpu)}
        self.children = {}        # index -> (Popen, spec, prochain relancement autorisé)
        self.layout = []
        self.monitors_changed = True
        self.paused = False
        self.screensaver = ScreenSaver()
        self.running = True

    def _monitors(self):
        mons = glfw.get_monitors() or []
        primary = glfw.get_primary_monitor()
        specs = []
        for m in mons:
            x, y = glfw.get_monitor_pos(m)
            mode = glfw.get_video_mode(m)
            specs.append({"x": x, "y": y, "w": mode.size.width, "h": mode.size.height,
                          "primary": m == primary, "name": glfw.get_monitor_name(m)})
        specs.sort(key=lambda s: (not s["primary"], s["x"], s["y"]))
        for i, s in enumerate(specs):
            s["view"] = "hero" if i == 0 else SECONDARY_VIEWS[(i - 1) % len(SECONDARY_VIEWS)]
        return specs

    def _spawn(self, spec):
        cmd = [sys.executable, str(RENDERER), "--view", spec["view"],
               "--x", str(spec["x"]), "--y", str(spec["y"]),
               "--width", str(spec["w"]), "--height", str(spec["h"]), "--fps", str(self.fps)]
        if self.stats:
            cmd.append("--stats")
        if spec["view"] == "hero" and not self.tour:
            cmd.append("--no-tour")
        log.info("écran %s %dx%d+%d+%d -> vue %s", spec["name"], spec["w"], spec["h"],
                 spec["x"], spec["y"], spec["view"])
        return subprocess.Popen(cmd, env=self.env)

    def _stop_all(self):
        for proc, _spec, _ in self.children.values():
            if proc.poll() is None:
                proc.send_signal(signal.SIGCONT)
                proc.terminate()
        for proc, _spec, _ in self.children.values():
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.children = {}

    def _rebuild(self):
        layout = self._monitors()
        if layout == self.layout and self.children:
            return
        self._stop_all()
        self.layout = layout
        for i, spec in enumerate(layout):
            self.children[i] = (self._spawn(spec), spec, 0.0)

    def run(self):
        glfw.set_monitor_callback(lambda *_: setattr(self, "monitors_changed", True))
        last_check = 0.0
        while self.running:
            glfw.wait_events_timeout(2.0)
            if self.monitors_changed:
                self.monitors_changed = False
                time.sleep(1.5)  # laisser le serveur X stabiliser la disposition
                self._rebuild()
            now = time.monotonic()
            if now - last_check < 2:
                continue
            last_check = now
            # relance des moteurs arrêtés (au plus une fois toutes les 10 s par écran)
            for key, (proc, spec, not_before) in list(self.children.items()):
                if proc.poll() is not None and now >= not_before:
                    log.warning("vue %s arrêtée (code %s), relance", spec["view"], proc.returncode)
                    self.children[key] = (self._spawn(spec), spec, now + 10)
            # pause pendant le verrouillage de la session
            locked = self.screensaver.active()
            if locked != self.paused:
                self.paused = locked
                sig = signal.SIGSTOP if locked else signal.SIGCONT
                for proc, _spec, _ in self.children.values():
                    if proc.poll() is None:
                        proc.send_signal(sig)
                log.info("session %s : animation %s", "verrouillée" if locked else "déverrouillée",
                         "en pause" if locked else "reprise")
        self._stop_all()


# --------------------------------------------------------------------------
def single_instance():
    fh = open(PID_FILE, "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("earth-wallpaper tourne déjà (utilise --stop pour l'arrêter)")
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


def stop_running():
    try:
        pid = int(PID_FILE.read_text().strip())
        os.kill(pid, signal.SIGTERM)
        print(f"arrêté (pid {pid})")
    except (FileNotFoundError, ValueError, ProcessLookupError):
        print("aucune instance en cours")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stop", action="store_true", help="arrête l'instance en cours")
    parser.add_argument("--fps", type=float, default=10, help="images par seconde (défaut 10)")
    parser.add_argument("--gpu", choices=sorted(GPU_ENV), default="intel",
                        help="carte graphique utilisée pour le rendu (défaut intel)")
    parser.add_argument("--stats", action="store_true",
                        help="les moteurs affichent leur cadence réelle toutes les 10 s")
    parser.add_argument("--no-tour", action="store_true",
                        help="écran principal : globe entier, sans la visite des capitales")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.stop:
        stop_running()
        return

    lock = single_instance()  # noqa: F841  (garde le verrou ouvert)
    if not TLE_FILE.exists():
        update_tle()  # premier lancement : on attend les données
    threading.Thread(target=tle_loop, daemon=True).start()
    threading.Thread(target=live_loop, daemon=True).start()
    threading.Thread(target=plane_loop, daemon=True).start()

    if not glfw.init():
        sys.exit("impossible d'initialiser glfw (pas de serveur X ?)")
    sup = Supervisor(args.fps, args.gpu, args.stats, tour=not args.no_tour)
    log.info("rendu à %g img/s sur la carte %s", args.fps, args.gpu)

    def _quit(*_):
        sup.running = False
        glfw.post_empty_event()
    signal.signal(signal.SIGTERM, _quit)
    signal.signal(signal.SIGINT, _quit)
    try:
        sup.run()
    finally:
        glfw.terminate()


if __name__ == "__main__":
    main()
