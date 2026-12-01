#!/usr/bin/env python3
"""Moteur de rendu OpenGL d'une vue « Terre + satellites » sur un écran.

Lancé par earth_wallpaper.py (un processus par écran). Peut aussi s'utiliser
seul pour tester :  renderer.py --windowed --view hero
"""

import argparse
import math
import os
import time
from pathlib import Path

import glfw
import moderngl
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from sgp4.api import Satrec, SatrecArray

ROOT = Path(__file__).resolve().parent
TEXTURES = ROOT / "assets" / "textures"
TLE_FILE = ROOT / "data" / "active.tle"
QUAKE_FILE = ROOT / "data" / "quakes.json"
AURORA_PNG = ROOT / "data" / "aurora.png"
AURORA_META = ROOT / "data" / "aurora.json"
CLOUD_FILE = ROOT / "data" / "clouds.jpg"
FONT = "/usr/share/fonts/truetype/ubuntu/Ubuntu-L.ttf"
FONT_REG = "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf"

R_EARTH = 6371.0
STEP = 2.0                      # secondes entre deux calculs SGP4 (interpolés)
STATIONS = {25544: "ISS", 48274: "TIANGONG"}
TRACK_N, TRACK_STEP = 90, 30.0  # trace des stations : 90 points sur 45 min
DEG = math.pi / 180

# Familles : (clé, couleur linéaire, taille, libellé de légende)
STYLES = {
    "station": ((1.0, 0.78, 0.35), 3.2, None),
    "starlink": ((0.42, 0.62, 1.0), 0.75, "Starlink"),
    "leo": ((0.75, 0.95, 1.0), 1.0, "orbite basse"),
    "meo": ((1.0, 0.66, 0.22), 2.0, "GNSS · MEO"),
    "geo": ((1.0, 0.38, 0.62), 2.3, "géostationnaires"),
    "heo": ((0.85, 0.55, 1.0), 1.4, "elliptiques"),
}
CONSTELLATION_LEO = ((0.35, 1.0, 0.8), 1.0)   # OneWeb, Kuiper
QUAKE_COLOR = (1.0, 0.32, 0.10)
AURORA_COLOR = (0.25, 1.0, 0.55)
# Deux couches d'aurore : verte (oxygène, ~110 km) puis rouge plus haut (~250 km)
AURORA_LAYERS = ((1.017, (0.25, 1.0, 0.50), 0.8), (1.038, (1.0, 0.22, 0.42), 0.25))
QUAKE_WINDOW = 7 * 86400        # séismes affichés : la dernière semaine
QUAKE_LABEL_MAG = 5.5           # nom affiché (vue principale) au-delà, pendant 48 h


# ---------------------------------------------------------------------------
# Mathématiques
# ---------------------------------------------------------------------------
def perspective(fovy_deg, aspect, near, far):
    f = 1.0 / math.tan(fovy_deg * DEG / 2)
    m = np.zeros((4, 4), dtype="f4")
    m[0, 0] = f / aspect
    m[1, 1] = f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = 2 * far * near / (near - far)
    m[3, 2] = -1
    return m


def look_at(eye, target, up):
    f = target - eye
    f = f / np.linalg.norm(f)
    s = np.cross(f, up)
    s = s / np.linalg.norm(s)
    u = np.cross(s, f)
    m = np.identity(4, dtype="f4")
    m[0, :3], m[1, :3], m[2, :3] = s, u, -f
    m[0, 3], m[1, 3], m[2, 3] = -s @ eye, -u @ eye, f @ eye
    return m


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    m = np.identity(4, dtype="f4")
    m[0, 0], m[0, 2], m[2, 0], m[2, 2] = c, s, -s, c
    return m


def gl(m):
    return np.ascontiguousarray(m.T, dtype="f4").tobytes()


def julian(t):
    return t / 86400.0 + 2440587.5


def gmst(t):
    d = julian(t) - 2451545.0
    return ((280.46061837 + 360.98564736629 * d) % 360) * DEG


def sun_direction(t):
    """Direction du Soleil dans le repère de rendu (ECI x,y,z -> x,z,-y)."""
    n = julian(t) - 2451545.0
    L = (280.460 + 0.9856474 * n) * DEG
    g = (357.528 + 0.9856003 * n) * DEG
    lam = L + (1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) * DEG
    eps = (23.439 - 0.0000004 * n) * DEG
    x, y, z = math.cos(lam), math.cos(eps) * math.sin(lam), math.sin(eps) * math.sin(lam)
    v = np.array([x, z, -y], dtype="f4")
    return v / np.linalg.norm(v)


def sphere(radius, wseg, hseg):
    """Sphère UV, même convention que three.js (u=0.5 -> longitude 0 sur +x)."""
    u = np.linspace(0, 1, wseg + 1)
    v = np.linspace(0, 1, hseg + 1)
    U, V = np.meshgrid(u, v)
    phi, theta = U * 2 * math.pi, V * math.pi
    pos = np.stack([-np.cos(phi) * np.sin(theta), np.cos(theta), np.sin(phi) * np.sin(theta)], -1)
    data = np.concatenate([pos.reshape(-1, 3) * radius, np.stack([U, 1 - V], -1).reshape(-1, 2)], 1)
    idx = []
    for iy in range(hseg):
        for ix in range(wseg):
            a, b = iy * (wseg + 1) + ix + 1, iy * (wseg + 1) + ix
            c, d = (iy + 1) * (wseg + 1) + ix, (iy + 1) * (wseg + 1) + ix + 1
            if iy != 0:
                idx += [a, b, d]
            if iy != hseg - 1:
                idx += [b, c, d]
    return data.astype("f4"), np.array(idx, dtype="i4")


def to_srgb(c):
    return tuple(round(255 * (12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055)) for x in c)


# ---------------------------------------------------------------------------
# Shaders
# ---------------------------------------------------------------------------
EARTH_VS = """
#version 330
uniform mat4 uProj, uView, uModel;
in vec3 in_pos; in vec2 in_uv;
out vec2 vUv; out vec3 vN; out vec3 vP;
void main() {
    vUv = in_uv;
    vN = mat3(uModel) * in_pos;
    vec4 wp = uModel * vec4(in_pos, 1.0);
    vP = wp.xyz;
    gl_Position = uProj * uView * wp;
}
"""

EARTH_FS = """
#version 330
uniform sampler2D dayMap, nightMap, brcMap, cloudMap;
uniform vec3 uSun, uCam; uniform float uCloudShift, uLiveClouds;
in vec2 vUv; in vec3 vN; in vec3 vP;
out vec4 fragColor;
void main() {
    vec3 n = normalize(vN);
    vec3 v = normalize(uCam - vP);
    float mu = dot(n, uSun);
    float light = max(mu, 0.0);
    float dayMix = smoothstep(-0.10, 0.22, mu);

    vec3 day = pow(texture(dayMap, vUv).rgb, vec3(2.2));
    vec3 night = pow(texture(nightMap, vUv).rgb, vec3(2.2));
    float rough = texture(brcMap, vUv).g;
    float cloud = uLiveClouds > 0.5
        ? 0.9 * smoothstep(0.38, 0.92, texture(cloudMap, vUv).r)    // nuages réels du jour
        : smoothstep(0.18, 0.95, texture(brcMap, vUv + vec2(uCloudShift, 0.0)).b);
    float ocean = 1.0 - smoothstep(0.05, 0.35, rough);

    vec3 h = normalize(uSun + v);
    float spec = pow(max(dot(n, h), 0.0), 70.0) * ocean * light;
    vec3 dayCol = day * (0.03 + 1.25 * light) + vec3(1.0, 0.86, 0.66) * spec * 0.9;
    dayCol = mix(dayCol, vec3(1.0) * (0.02 + 1.15 * light), cloud * 0.92);

    vec3 lights = night * night * 1.6 * (1.0 - 0.75 * cloud);
    vec3 col = mix(lights, dayCol, dayMix);

    float fres = pow(1.0 - max(dot(n, v), 0.0), 3.0);
    col += vec3(0.30, 0.58, 1.0) * fres * smoothstep(0.0, 0.3, mu)
         + vec3(1.0, 0.42, 0.15) * fres * exp(-pow(mu / 0.07, 2.0)) * 0.55;
    col = mix(col, vec3(0.30, 0.55, 1.0) * light, 0.18 * fres);

    fragColor = vec4(pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2)), 1.0);
}
"""

ATMO_VS = """
#version 330
uniform mat4 uProj, uView;
in vec3 in_pos; in vec2 in_uv;
out vec3 vP;
void main() { vP = in_pos; gl_Position = uProj * uView * vec4(in_pos, 1.0); }
"""

ATMO_FS = """
#version 330
uniform vec3 uSun, uCam;
in vec3 vP;
out vec4 fragColor;
void main() {
    vec3 dir = normalize(vP - uCam);
    float t = -dot(uCam, dir);
    vec3 closest = uCam + dir * max(t, 0.0);
    float h = length(closest) - 1.0;          // altitude minimale du rayon
    if (h < 0.0) discard;
    float density = exp(-h / 0.018) * 0.9 + exp(-h / 0.06) * 0.25;
    float mu = dot(normalize(closest), uSun);
    float lit = smoothstep(-0.16, 0.20, mu);
    vec3 col = mix(vec3(1.0, 0.40, 0.12), vec3(0.32, 0.60, 1.0), smoothstep(-0.04, 0.32, mu));
    fragColor = vec4(pow(col * density * lit * 1.3, vec3(1.0 / 2.2)), 1.0);
}
"""

SAT_VS = """
#version 330
uniform mat4 uProj, uView;
uniform float uT, uScale; uniform vec3 uSun;
in vec3 in_a; in vec3 in_b; in vec3 in_color; in float in_size;
out vec3 vColor;
void main() {
    vec3 p = mix(in_a, in_b, uT);
    float s = dot(p, uSun);
    float axis = length(p - s * uSun);
    float lit = max(step(0.0, s), smoothstep(0.97, 1.03, axis));     // ombre de la Terre
    vec4 mv = uView * vec4(p, 1.0);
    gl_Position = uProj * mv;
    float px = in_size * 15.0 * uScale / -mv.z;
    float dim = clamp(px / 2.2, 0.6, 1.0);
    gl_PointSize = clamp(px, 2.2, 10.0);
    vColor = in_color * mix(0.16, 1.0, lit) * dim * step(0.5, length(p));
}
"""

SAT_FS = """
#version 330
in vec3 vColor;
out vec4 fragColor;
void main() {
    float d = length(gl_PointCoord - 0.5) * 2.0;
    float a = smoothstep(1.0, 0.0, d);
    fragColor = vec4(vColor * a * 0.95, 1.0);
}
"""

STAR_VS = """
#version 330
uniform mat4 uProj, uView;
in vec3 in_pos; in vec3 in_color; in float in_size;
out vec3 vColor;
void main() {
    vColor = in_color;
    gl_Position = uProj * vec4(mat3(uView) * in_pos, 1.0);
    gl_PointSize = in_size;
}
"""

STAR_FS = """
#version 330
in vec3 vColor;
out vec4 fragColor;
void main() {
    float d = length(gl_PointCoord - 0.5) * 2.0;
    fragColor = vec4(vColor * smoothstep(1.0, 0.2, d), 1.0);
}
"""

LINE_VS = """
#version 330
uniform mat4 uProj, uView;
in vec3 in_pos; in vec3 in_color;
out vec3 vColor;
void main() { vColor = in_color; gl_Position = uProj * uView * vec4(in_pos, 1.0); }
"""

LINE_FS = """
#version 330
in vec3 vColor;
out vec4 fragColor;
void main() { fragColor = vec4(vColor, 1.0); }
"""

AURORA_VS = """
#version 330
uniform mat4 uProj, uView, uModel; uniform float uR;
in vec3 in_pos;
out vec3 vLocal; out vec3 vW;
void main() {
    vLocal = in_pos;
    vec4 wp = uModel * vec4(in_pos * uR, 1.0);
    vW = wp.xyz;
    gl_Position = uProj * uView * wp;
}
"""

AURORA_FS = """
#version 330
uniform sampler2D auroraMap;
uniform vec3 uSun, uCam, uColor; uniform float uTime, uGain;
in vec3 vLocal; in vec3 vW;
out vec4 fragColor;
const float PI = 3.14159265;
float hash(float n) { return fract(sin(n * 12.9898) * 43758.5453); }
// bruit 1D périodique (période p, entière) : pas de couture à ±180°
float noise(float x, float p) {
    float i = floor(x), f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(hash(mod(i, p)), hash(mod(i + 1.0, p)), f);
}
void main() {
    vec3 q = normalize(vLocal);
    float lat = asin(clamp(q.y, -1.0, 1.0));
    float lon = atan(-q.z, q.x);                       // est positif, 0 à Greenwich
    vec2 uv = vec2(fract(lon / (2.0 * PI) + 0.5 / 360.0), (degrees(lat) + 90.5) / 181.0);
    float prob = texture(auroraMap, uv).r * 100.0;     // probabilité OVATION, %
    float a = smoothstep(1.5, 20.0, prob) * (0.8 + prob / 40.0);
    if (a < 0.002) discard;
    vec3 n = normalize(vW);
    vec3 v = normalize(uCam - vW);
    float mu = dot(n, uSun);
    float night = mix(0.10, 1.0, smoothstep(0.15, -0.12, mu));
    float limb = 1.0 / max(abs(dot(n, v)), 0.2);       // couche vue en biais : plus dense
    // rideaux : rayons fins irréguliers qui dérivent, sur de grandes ondulations
    float d = degrees(lon) + 180.0;                    // 0..360
    float band = 0.35 + 0.65 * noise(d * 0.1 + uTime * 0.004, 36.0);
    float rays = 0.6 * pow(noise(d * 1.5 + uTime * 0.12, 540.0), 2.0)
               + 0.4 * pow(noise(d * 4.0 - uTime * 0.31, 1440.0), 3.0);
    float sh = band * (0.30 + 1.4 * rays);
    fragColor = vec4(uColor * a * night * limb * sh * uGain, 1.0);
}
"""

QUAKE_VS = """
#version 330
uniform mat4 uProj, uView, uModel; uniform float uNow;
in vec2 in_corner;
in vec3 in_c; in vec3 in_e1; in vec3 in_e2; in float in_r; in float in_t0; in float in_seed;
out vec2 vQ; out float vAge; out float vSeed;
void main() {
    vec3 p = in_c * 1.003 + (in_e1 * in_corner.x + in_e2 * in_corner.y) * in_r;
    vQ = in_corner; vAge = uNow - in_t0; vSeed = in_seed;
    gl_Position = uProj * uView * uModel * vec4(p, 1.0);
}
"""

QUAKE_FS = """
#version 330
uniform float uNow;
in vec2 vQ; in float vAge; in float vSeed;
out vec4 fragColor;
void main() {
    float d = length(vQ);
    if (d > 1.0 || vAge < 0.0) discard;
    float hours = vAge / 3600.0;
    float fresh = exp(-hours / 6.0);                       // 1 au moment du séisme
    float fade = clamp(1.0 - vAge / 604800.0, 0.0, 1.0);   // s'éteint en 7 jours
    vec3 warm = vec3(1.0, 0.32, 0.10), old = vec3(0.80, 0.36, 0.10), hot = vec3(1.0, 0.85, 0.65);
    vec3 col = mix(old, warm, fresh);
    float dot_ = exp(-pow(d / 0.16, 2.0)) + 0.22 * exp(-pow(d / 0.42, 2.0));
    float a = dot_ * mix(0.45, 1.0, fresh) * (0.3 + 0.7 * fade);
    float rings = 0.0;
    if (hours < 24.0) {                                    // ondes pendant 24 h
        float period = mix(5.0, 2.5, fresh);
        for (int i = 0; i < 2; i++) {
            float ph = fract(uNow / period + vSeed + 0.5 * float(i));
            rings += exp(-pow((d - ph) / 0.07, 2.0)) * (1.0 - ph) * (1.0 - ph);
        }
        rings *= mix(0.3, 1.1, fresh) * smoothstep(24.0, 18.0, hours);
    }
    vec3 c = (col * a + mix(warm, hot, fresh * 0.7) * rings) * smoothstep(1.0, 0.8, d);
    fragColor = vec4(c, 1.0);
}
"""

QUAD_VS = """
#version 330
uniform vec4 uRect;   // x, y, w, h en NDC (coin bas-gauche)
in vec2 in_pos;
out vec2 vUv;
void main() { vUv = vec2(in_pos.x, 1.0 - in_pos.y); gl_Position = vec4(uRect.xy + in_pos * uRect.zw, 0.0, 1.0); }
"""

QUAD_FS = """
#version 330
uniform sampler2D tex;
in vec2 vUv;
out vec4 fragColor;
void main() { fragColor = texture(tex, vUv); }
"""


# ---------------------------------------------------------------------------
# Satellites
# ---------------------------------------------------------------------------
def classify(name, sat, norad):
    rev_per_day = sat.no_kozai * 1440 / (2 * math.pi)
    ecc = sat.ecco
    n = name.upper()
    if norad in STATIONS:
        return "station", None
    if n.startswith("STARLINK"):
        return "starlink", None
    if n.startswith(("ONEWEB", "KUIPER")):
        return "leo", CONSTELLATION_LEO
    if 0.9 < rev_per_day < 1.1 and ecc < 0.1:
        return "geo", None
    if 1.5 <= rev_per_day < 11 and ecc < 0.3:
        return "meo", None
    if rev_per_day >= 11:
        return "leo", None
    return "heo", None


class Catalog:
    def __init__(self, path):
        lines = [ln.rstrip() for ln in path.read_text(errors="replace").splitlines() if ln.strip()]
        sats, colors, sizes, cats, stations = [], [], [], [], []
        for i in range(1, len(lines)):
            if not (lines[i].startswith("2 ") and lines[i - 1].startswith("1 ")):
                continue
            prev = lines[i - 2] if i >= 2 else ""
            name = "" if prev.startswith(("1 ", "2 ")) else prev.strip()
            try:
                sat = Satrec.twoline2rv(lines[i - 1], lines[i])
                norad = int(lines[i - 1][2:7])
            except Exception:  # noqa: BLE001
                continue
            cat, override = classify(name, sat, norad)
            color, size, _ = STYLES[cat]
            if override:
                color, size = override
            if cat == "station":
                stations.append((len(sats), STATIONS[norad], sat))
            sats.append(sat)
            colors.append(color)
            sizes.append(size)
            cats.append(cat)
        self.array = SatrecArray(sats)
        self.count = len(sats)
        self.colors = np.array(colors, dtype="f4")
        self.sizes = np.array(sizes, dtype="f4")
        self.counts = {k: cats.count(k) for k in STYLES}
        self.stations = stations

    def positions(self, t):
        jd = julian(t)
        whole = math.floor(jd)
        e, r, _ = self.array.sgp4(np.array([whole], dtype="f8"), np.array([jd - whole]))
        r = r[:, 0, :] / R_EARTH
        bad = (e[:, 0] != 0) | ~np.isfinite(r).all(1)
        r[bad] = 0.0
        return np.stack([r[:, 0], r[:, 2], -r[:, 1]], 1).astype("f4")

    @staticmethod
    def track(sat, t):
        times = t - (TRACK_N - 1 - np.arange(TRACK_N)) * TRACK_STEP
        jd = julian(times)
        whole = np.floor(jd)
        e, r, _ = sat.sgp4_array(whole, jd - whole)
        r = r / R_EARTH
        return np.stack([r[:, 0], r[:, 2], -r[:, 1]], 1).astype("f4")


def load_quakes(path, now):
    """Séismes de la dernière semaine : [(t, lat, lon, profondeur, mag, région)]."""
    import json
    events = json.loads(path.read_text())["events"]
    return sorted((e[1:] for e in events if now - QUAKE_WINDOW < e[1] <= now + 60),
                  key=lambda e: e[0])


def surface_point(lat, lon):
    """Point de la sphère unité, repère terrestre du rendu (même convention que sphere())."""
    la, lo = lat * DEG, lon * DEG
    return np.array([math.cos(la) * math.cos(lo), math.sin(la), -math.cos(la) * math.sin(lo)])


# ---------------------------------------------------------------------------
# Fenêtre X11
# ---------------------------------------------------------------------------
def make_window(args):
    if not glfw.init():
        raise SystemExit("glfw.init a échoué")
    glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
    glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
    glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)
    glfw.window_hint(glfw.SAMPLES, 4)
    title = f"earth-wallpaper-{args.view}"
    if args.windowed:
        win = glfw.create_window(args.width or 1280, args.height or 720, title, None, None)
        glfw.make_context_current(win)
        return win
    glfw.window_hint(glfw.DECORATED, False)
    glfw.window_hint(glfw.VISIBLE, False)
    glfw.window_hint(glfw.FOCUS_ON_SHOW, False)
    glfw.window_hint(glfw.FOCUSED, False)
    glfw.window_hint(glfw.MOUSE_PASSTHROUGH, True)   # zone de clic vide (glfw ≥ 3.4)
    win = glfw.create_window(args.width, args.height, title, None, None)
    glfw.set_window_pos(win, args.x, args.y)
    _x11_desktop_hints(glfw.get_x11_window(win))
    glfw.show_window(win)
    glfw.set_window_pos(win, args.x, args.y)
    glfw.make_context_current(win)
    return win


def _x11_desktop_hints(xid):
    """Type « bureau », sans barre des tâches, et totalement transparent aux clics."""
    from Xlib import X, display
    from Xlib.ext import shape

    d = display.Display()
    w = d.create_resource_object("window", xid)
    atom = d.intern_atom
    w.change_property(atom("_NET_WM_WINDOW_TYPE"), atom("ATOM"), 32, [atom("_NET_WM_WINDOW_TYPE_DESKTOP")])
    w.change_property(atom("_NET_WM_STATE"), atom("ATOM"), 32,
                      [atom("_NET_WM_STATE_SKIP_TASKBAR"), atom("_NET_WM_STATE_SKIP_PAGER"),
                       atom("_NET_WM_STATE_BELOW"), atom("_NET_WM_STATE_STICKY")])
    w.change_property(atom("_NET_WM_DESKTOP"), atom("CARDINAL"), 32, [0xFFFFFFFF])
    if d.has_extension("SHAPE"):
        w.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0, [])
    d.flush()
    d.close()


class ClickThrough:
    """Garantit que la fenêtre ne capte aucun clic (zone d'entrée X vide).

    La zone posée avant l'affichage peut être perdue au moment où la fenêtre
    est affichée ; on la vérifie après coup puis régulièrement.
    """

    def __init__(self, xid):
        from Xlib import display
        self.d = display.Display()
        self.w = self.d.create_resource_object("window", xid)
        self.ok = self.d.has_extension("SHAPE")

    def ensure(self):
        if not self.ok:
            return
        from Xlib import X
        from Xlib.ext import shape
        try:
            if self.w.shape_get_rectangles(shape.SK.Input).rectangles:
                self.w.shape_rectangles(shape.SO.Set, shape.SK.Input, X.Unsorted, 0, 0, [])
                self.d.flush()
                print("zone de clic rétablie (vide)", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"vérification de la zone de clic impossible : {exc}", flush=True)


# ---------------------------------------------------------------------------
# Rendu
# ---------------------------------------------------------------------------
class Scene:
    def __init__(self, ctx, args, width, height):
        self.ctx, self.view, self.w, self.h = ctx, args.view, width, height
        ctx.enable(moderngl.PROGRAM_POINT_SIZE)

        self.p_earth = ctx.program(vertex_shader=EARTH_VS, fragment_shader=EARTH_FS)
        self.p_atmo = ctx.program(vertex_shader=ATMO_VS, fragment_shader=ATMO_FS)
        self.p_sat = ctx.program(vertex_shader=SAT_VS, fragment_shader=SAT_FS)
        self.p_star = ctx.program(vertex_shader=STAR_VS, fragment_shader=STAR_FS)
        self.p_line = ctx.program(vertex_shader=LINE_VS, fragment_shader=LINE_FS)
        self.p_quad = ctx.program(vertex_shader=QUAD_VS, fragment_shader=QUAD_FS)
        self.p_quake = ctx.program(vertex_shader=QUAKE_VS, fragment_shader=QUAKE_FS)
        self.p_aurora = ctx.program(vertex_shader=AURORA_VS, fragment_shader=AURORA_FS)
        data, idx = sphere(1.0, 192, 96)
        self.aurora = ctx.vertex_array(self.p_aurora, [(ctx.buffer(data), "3f 2x4", "in_pos")], ctx.buffer(idx))
        self.p_aurora["auroraMap"] = 4
        self.tex_aurora, self.kp = None, None
        self.tex_clouds = None
        self.p_earth["cloudMap"] = 3
        self.quake_corners = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype="f4"))
        self.quakes, self.quake_vao, self.quake_ref = [], None, 0.0
        self.quake_labels = []

        data, idx = sphere(1.0, 160, 80)
        self.earth = ctx.vertex_array(self.p_earth, [(ctx.buffer(data), "3f 2f", "in_pos", "in_uv")],
                                      ctx.buffer(idx))
        data, idx = sphere(1.12, 96, 48)
        self.atmo = ctx.vertex_array(self.p_atmo, [(ctx.buffer(data), "3f 2x4", "in_pos")], ctx.buffer(idx))

        self.tex_day = self._texture("earth_day_4096.jpg")
        self.tex_night = self._texture("earth_night_4096.jpg")
        self.tex_brc = self._texture("earth_bump_roughness_clouds_4096.jpg")
        self.tex_brc.repeat_x = True
        self.p_earth["dayMap"] = 0
        self.p_earth["nightMap"] = 1
        self.p_earth["brcMap"] = 2

        self._make_stars()
        quad = np.array([0, 0, 1, 0, 0, 1, 1, 1], dtype="f4")
        self.quad = ctx.vertex_array(self.p_quad, [(ctx.buffer(quad), "2f", "in_pos")])
        self.p_quad["tex"] = 0

        self.catalog = None
        self.tracks = {}
        self.hud_tex = None
        self.hud_size = (0, 0)
        self.labels = {}

    # --- ressources ------------------------------------------------------
    def _texture(self, name):
        img = Image.open(TEXTURES / name).convert("RGB").transpose(Image.FLIP_TOP_BOTTOM)
        tex = self.ctx.texture(img.size, 3, img.tobytes())
        tex.build_mipmaps()
        tex.anisotropy = 8.0
        return tex

    def set_clouds(self, path):
        img = Image.open(path).convert("L").transpose(Image.FLIP_TOP_BOTTOM)
        tex = self.ctx.texture(img.size, 1, img.tobytes())
        tex.build_mipmaps()
        tex.anisotropy = 8.0
        tex.repeat_y = False
        if self.tex_clouds:
            self.tex_clouds.release()
        self.tex_clouds = tex

    def set_aurora(self, png, meta):
        import json
        img = Image.open(png).convert("L")          # ligne 0 = latitude -90
        tex = self.ctx.texture(img.size, 1, img.tobytes())
        tex.repeat_y = False
        tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        if self.tex_aurora:
            self.tex_aurora.release()
        self.tex_aurora = tex
        try:
            self.kp = json.loads(meta.read_text()).get("kp")
        except (OSError, ValueError):
            self.kp = None
        self.hud_next = 0.0

    def _make_stars(self):
        rng = np.random.default_rng(7)
        n = 7000
        u = rng.uniform(-1, 1, n)
        th = rng.uniform(0, 2 * math.pi, n)
        s = np.sqrt(1 - u * u)
        pos = np.stack([s * np.cos(th), u, s * np.sin(th)], 1) * 900
        b = rng.random(n) ** 6 * 0.9 + 0.05
        temp = rng.random(n)
        col = np.ones((n, 3))
        col[temp < 0.15] = (1.0, 0.8, 0.6)
        col[temp > 0.8] = (0.7, 0.8, 1.0)
        col *= b[:, None]
        size = 1.0 + rng.random(n) ** 8 * 2.2
        data = np.concatenate([pos, col, size[:, None]], 1).astype("f4")
        self.stars = self.ctx.vertex_array(
            self.p_star, [(self.ctx.buffer(data), "3f 3f 1f", "in_pos", "in_color", "in_size")])

    def set_catalog(self, catalog):
        self.catalog = catalog
        n = catalog.count
        self.buf_pos = [self.ctx.buffer(reserve=n * 12, dynamic=True) for _ in range(3)]
        self.buf_style = self.ctx.buffer(np.concatenate([catalog.colors, catalog.sizes[:, None]], 1).astype("f4"))
        self.slot_k = [None, None, None]   # index temporel k stocké dans chaque emplacement
        self.cpu_pos = [None, None, None]
        self.sat_vaos = {}
        self.tracks = {}
        for index, name, sat in catalog.stations:
            col = np.array([(1.0 * a, 0.72 * a, 0.3 * a) for a in
                            (np.arange(TRACK_N + 1) / TRACK_N) ** 2.2 * 0.7], dtype="f4")
            pos_buf = self.ctx.buffer(reserve=(TRACK_N + 1) * 12, dynamic=True)
            vao = self.ctx.vertex_array(self.p_line, [(pos_buf, "3f", "in_pos"),
                                                      (self.ctx.buffer(col), "3f", "in_color")])
            self.tracks[index] = {"name": name, "sat": sat, "buf": pos_buf, "vao": vao,
                                  "pts": None, "next": 0.0}
        self.labels = {name: self._text_texture(name, FONT_REG, 11, (255, 215, 140), spacing=2)
                       for _, name, _ in catalog.stations} if self.view == "hero" else {}
        self.hud_next = 0.0

    def _vao(self, ia, ib):
        key = (ia, ib)
        if key not in self.sat_vaos:
            self.sat_vaos[key] = self.ctx.vertex_array(self.p_sat, [
                (self.buf_pos[ia], "3f", "in_a"),
                (self.buf_pos[ib], "3f", "in_b"),
                (self.buf_style, "3f 1f", "in_color", "in_size"),
            ])
        return self.sat_vaos[key]

    def set_quakes(self, quakes):
        self.quakes = quakes
        if self.quake_vao:
            self.quake_vao.release()
            self.quake_vao = None
        for tex, _ in self.quake_labels:
            tex[0].release()
        self.quake_labels = []
        self.hud_next = 0.0
        if not quakes:
            return
        self.quake_ref = quakes[0][0]
        rows = []
        for i, (t, lat, lon, _depth, mag, region) in enumerate(quakes):
            c = surface_point(lat, lon)
            e1 = np.cross([0.0, 1.0, 0.0], c)
            if np.linalg.norm(e1) < 1e-6:
                e1 = np.array([1.0, 0.0, 0.0])
            e1 /= np.linalg.norm(e1)
            e2 = np.cross(c, e1)
            r = 0.028 * 1.45 ** (max(mag, 2.5) - 2.5)
            seed = (i * 0.618034) % 1.0
            rows.append([*c, *e1, *e2, r, t - self.quake_ref, seed])
        if self.view == "hero":
            # Étiquettes : les plus forts des dernières 48 h, un seul par zone (~800 km)
            chosen = []
            strong = [q for q in quakes if q[4] >= QUAKE_LABEL_MAG and time.time() - q[0] < 2 * 86400]
            for t, lat, lon, _depth, mag, region in sorted(strong, key=lambda q: -q[4]):
                c = surface_point(lat, lon)
                if len(chosen) < 4 and all(c @ other < math.cos(7 * DEG)
                                           for other in chosen):
                    chosen.append(c)
                    text = f"M{mag:.1f} · {region}" if region else f"M{mag:.1f}"
                    self.quake_labels.append(
                        (self._text_texture(text, FONT_REG, 11, (255, 150, 110), spacing=1), c, t))
        self.quake_vao = self.ctx.vertex_array(self.p_quake, [
            (self.quake_corners, "2f", "in_corner"),
            (self.ctx.buffer(np.array(rows, dtype="f4")), "3f 3f 3f 1f 1f 1f /i",
             "in_c", "in_e1", "in_e2", "in_r", "in_t0", "in_seed"),
        ])

    # --- images clés SGP4 ------------------------------------------------
    def update_frames(self, now):
        """Positions aux instants k*STEP et (k+1)*STEP, plus une d'avance.

        Trois emplacements tournants : l'image k+2 est calculée dès qu'on
        entre dans l'intervalle k, donc jamais au moment où on en a besoin.
        """
        if self.catalog is None:
            return None
        k = math.floor(now / STEP)
        for kk in (k, k + 1, k + 2):
            slot = kk % 3
            if self.slot_k[slot] != kk:
                pos = self.catalog.positions(kk * STEP)
                self.buf_pos[slot].write(pos.tobytes())
                self.cpu_pos[slot] = pos
                self.slot_k[slot] = kk
        ia, ib = k % 3, (k + 1) % 3
        return self._vao(ia, ib), (now - k * STEP) / STEP, ia, ib

    # --- caméra ------------------------------------------------------------
    def camera(self, now, sun):
        sun_az = math.atan2(sun[2], sun[0])
        aspect = self.w / self.h
        offset = 0.0
        if self.view == "wide":
            fov, dist = 40, 11.5
            az = sun_az + 0.75 + 0.5 * math.sin(now / 1500)
            el = 0.40 + 0.12 * math.sin(now / 700)
            eye = np.array([math.cos(az) * math.cos(el), math.sin(el), math.sin(az) * math.cos(el)]) * dist
            view = look_at(eye, np.zeros(3), np.array([0, 1, 0.0]))
        elif self.view == "limb":
            # Survol en orbite inclinée, regard vers l'horizon dans le sens du déplacement
            fov = 48
            th = now / 7200 * 2 * math.pi
            inc = 52 * DEG
            e1, e2 = np.array([1.0, 0, 0]), np.array([0, math.sin(inc), -math.cos(inc)])
            radial = e1 * math.cos(th) + e2 * math.sin(th)
            tangent = -e1 * math.sin(th) + e2 * math.cos(th)
            eye = radial * 1.75
            a = 43 * DEG
            fwd = -radial * math.cos(a) + tangent * math.sin(a)
            view = look_at(eye, eye + fwd, radial)
        else:
            fov = 30
            az = sun_az + 1.05 + 0.35 * math.sin(now / 900)
            el = 0.12 + 0.28 * math.sin(now / 1300)
            eye = np.array([math.cos(az) * math.cos(el), math.sin(el), math.sin(az) * math.cos(el)]) * 5.4
            view = look_at(eye, np.zeros(3), np.array([0, 1, 0.0]))
            offset = 0.28        # Terre décalée vers la droite (icônes à gauche)
        proj = perspective(fov, aspect, 0.01, 2000)
        if offset:
            proj[0] += offset * proj[3]
        return proj, view, eye.astype("f4")

    # --- texte ---------------------------------------------------------------
    def _text_texture(self, text, font_path, size, color, spacing=0):
        font = ImageFont.truetype(font_path, size)
        w = int(font.getlength(text) + spacing * len(text)) + 8
        img = Image.new("RGBA", (w, size + 10), (0, 0, 0, 0))
        dr = ImageDraw.Draw(img)
        x = 4
        for ch in text:
            dr.text((x, 3), ch, font=font, fill=(*color, 230))
            x += font.getlength(ch) + spacing
        return self._upload_rgba(img)

    def _upload_rgba(self, img):
        a = np.asarray(img).astype("f4") / 255.0
        a[..., :3] *= a[..., 3:4]             # alpha prémultiplié
        tex = self.ctx.texture(img.size, 4, (a * 255).astype("u1").tobytes())
        tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        return tex, img.size

    def _hud(self, now):
        c = self.catalog
        big = ImageFont.truetype(FONT, 15)
        small = ImageFont.truetype(FONT, 13)
        stamp = time.strftime("%H:%M:%S", time.gmtime(now))
        line1 = f"{c.count:,} satellites actifs · {stamp} UTC".replace(",", " ")
        items = [(STYLES[k][0], f"{STYLES[k][2]} {c.counts[k]:,}".replace(",", " "))
                 for k in ("starlink", "leo", "meo", "geo", "heo") if c.counts.get(k)]
        if self.quakes:
            items.append((QUAKE_COLOR, f"séismes 7 j {len(self.quakes)}"))
        if self.tex_aurora and self.kp is not None:
            items.append((AURORA_COLOR, f"aurores Kp {self.kp:.1f}".replace(".", ",")))
        w2 = sum(int(small.getlength(t)) + 30 for _, t in items)
        W = max(int(big.getlength(line1)), w2) + 10
        img = Image.new("RGBA", (W, 46), (0, 0, 0, 0))
        dr = ImageDraw.Draw(img)
        dr.text((W - big.getlength(line1) - 2, 2), line1, font=big, fill=(235, 240, 255, 190))
        x = W - w2
        for rgb, text in items:
            x += 14
            dr.ellipse((x, 30, x + 6, 36), fill=(*to_srgb(rgb), 255))
            dr.text((x + 12, 24), text, font=small, fill=(220, 230, 255, 140))
            x += 16 + int(small.getlength(text))
        if self.hud_tex:
            self.hud_tex[0].release()
        self.hud_tex = self._upload_rgba(img)

    def _draw_quad(self, tex_size, x_px, y_px):
        """Dessine une texture à la position (x_px, y_px) = coin haut-gauche, en pixels."""
        tex, (tw, th) = tex_size
        tex.use(0)
        x = x_px / self.w * 2 - 1
        y = 1 - (y_px + th) / self.h * 2
        self.p_quad["uRect"] = (x, y, tw / self.w * 2, th / self.h * 2)
        self.quad.render(moderngl.TRIANGLE_STRIP)

    # --- image ---------------------------------------------------------------
    def render(self, now):
        ctx = self.ctx
        sun = sun_direction(now)
        proj, view, eye = self.camera(now, sun)
        P, V = gl(proj), gl(view)
        ctx.clear(0, 0, 0, 1, depth=1.0)

        # étoiles
        ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = moderngl.ONE, moderngl.ONE
        self.p_star["uProj"].write(P)
        self.p_star["uView"].write(V)
        self.stars.render(moderngl.POINTS)

        # Terre
        ctx.disable(moderngl.BLEND)
        ctx.enable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
        ctx.cull_face = "back"
        ctx.screen.depth_mask = True
        pe = self.p_earth
        pe["uProj"].write(P)
        pe["uView"].write(V)
        pe["uModel"].write(gl(rot_y(gmst(now))))
        pe["uSun"].value = tuple(sun)
        pe["uCam"].value = tuple(eye)
        pe["uCloudShift"].value = (now / 86400 * 0.15) % 1.0
        pe["uLiveClouds"].value = 1.0 if self.tex_clouds else 0.0
        self.tex_day.use(0)
        self.tex_night.use(1)
        self.tex_brc.use(2)
        if self.tex_clouds:
            self.tex_clouds.use(3)
        self.earth.render()

        # atmosphère
        ctx.enable(moderngl.BLEND)
        ctx.blend_func = moderngl.ONE, moderngl.ONE
        ctx.cull_face = "front"
        ctx.screen.depth_mask = False
        pa = self.p_atmo
        pa["uProj"].write(P)
        pa["uView"].write(V)
        pa["uSun"].value = tuple(sun)
        pa["uCam"].value = tuple(eye)
        self.atmo.render()

        # aurores (couches au-dessus des pôles, tournent avec la Terre)
        model = rot_y(gmst(now))
        if self.tex_aurora:
            ctx.cull_face = "back"
            pr = self.p_aurora
            pr["uProj"].write(P)
            pr["uView"].write(V)
            pr["uModel"].write(gl(model))
            pr["uSun"].value = tuple(sun)
            pr["uCam"].value = tuple(eye)
            pr["uTime"].value = now % 86400.0
            self.tex_aurora.use(4)
            for radius, color, gain in AURORA_LAYERS:
                pr["uR"].value = radius
                pr["uColor"].value = color
                pr["uGain"].value = gain
                self.aurora.render()
        ctx.disable(moderngl.CULL_FACE)

        # séismes (posés sur la surface, tournent avec la Terre)
        if self.quake_vao:
            pq = self.p_quake
            pq["uProj"].write(P)
            pq["uView"].write(V)
            pq["uModel"].write(gl(model))
            pq["uNow"].value = now - self.quake_ref
            self.quake_vao.render(moderngl.TRIANGLE_STRIP, instances=len(self.quakes))

        # satellites
        state = self.update_frames(now)
        station_pos = {}
        if state:
            vao, u, ia, ib = state
            ps = self.p_sat
            ps["uProj"].write(P)
            ps["uView"].write(V)
            ps["uT"].value = u
            ps["uScale"].value = self.h / 1080
            ps["uSun"].value = tuple(sun)
            vao.render(moderngl.POINTS)

            # traces des stations
            pa_, pb_ = self.cpu_pos[ia], self.cpu_pos[ib]
            self.p_line["uProj"].write(P)
            self.p_line["uView"].write(V)
            for index, tr in self.tracks.items():
                if now >= tr["next"]:
                    tr["pts"] = Catalog.track(tr["sat"], now)
                    tr["next"] = now + 10
                cur = pa_[index] + (pb_[index] - pa_[index]) * u
                station_pos[tr["name"]] = cur
                tr["buf"].write(np.vstack([tr["pts"], cur[None]]).astype("f4").tobytes())
                tr["vao"].render(moderngl.LINE_STRIP)

        ctx.screen.depth_mask = True

        # textes (vue principale)
        if self.view == "hero" and self.catalog:
            ctx.disable(moderngl.DEPTH_TEST)
            ctx.blend_func = moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
            if now >= self.hud_next:
                self._hud(now)
                self.hud_next = math.floor(now) + 1
            tw, th = self.hud_tex[1]
            self._draw_quad(self.hud_tex, self.w - tw - 36, self.h - th - 76)  # au-dessus du dock
            for name, p in station_pos.items():
                if name in self.labels and not self._occluded(p, eye):
                    clip = proj @ view @ np.append(p, 1.0)
                    if clip[3] > 0:
                        sx = (clip[0] / clip[3] + 1) / 2 * self.w
                        sy = (1 - clip[1] / clip[3]) / 2 * self.h
                        lab = self.labels[name]
                        self._draw_quad(lab, sx + 8, sy - lab[1][1] / 2)
            for lab, c, _t in self.quake_labels:
                p = model[:3, :3] @ c
                to_eye = eye - p
                if p @ to_eye < 0.35 * np.linalg.norm(to_eye):   # face cachée ou trop près du bord
                    continue
                clip = proj @ view @ np.append(p, 1.0)
                sx = (clip[0] / clip[3] + 1) / 2 * self.w
                sy = (1 - clip[1] / clip[3]) / 2 * self.h
                self._draw_quad(lab, sx + 10, sy - lab[1][1] / 2)

    @staticmethod
    def _occluded(p, eye):
        d = p - eye
        dist = np.linalg.norm(d)
        d = d / dist
        tc = -eye @ d
        return 0 < tc < dist and (eye @ eye - tc * tc) < 1.0


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--view", default="hero", choices=["hero", "wide", "limb"])
    ap.add_argument("--x", type=int, default=0)
    ap.add_argument("--y", type=int, default=0)
    ap.add_argument("--width", type=int, default=0)
    ap.add_argument("--height", type=int, default=0)
    ap.add_argument("--fps", type=float, default=30)
    ap.add_argument("--speed", type=float, default=1.0, help="accélération du temps (tests)")
    ap.add_argument("--windowed", action="store_true")
    ap.add_argument("--screenshot", help="enregistre une image après quelques secondes puis quitte")
    ap.add_argument("--stats", action="store_true", help="affiche la cadence réelle toutes les 10 s")
    args = ap.parse_args()

    win = make_window(args)
    glfw.swap_interval(0)
    ctx = moderngl.create_context()
    fb_w, fb_h = glfw.get_framebuffer_size(win)
    scene = Scene(ctx, args, fb_w, fb_h)
    if args.stats:
        print(f"[{args.view}] GPU : {ctx.info['GL_RENDERER']}", flush=True)

    click = None if args.windowed else ClickThrough(glfw.get_x11_window(win))
    next_click_check = 0.0
    tle_mtime = 0.0
    live_mtimes = {}
    live_sources = [
        (QUAKE_FILE, lambda: scene.set_quakes(load_quakes(QUAKE_FILE, time.time()))),
        (AURORA_PNG, lambda: scene.set_aurora(AURORA_PNG, AURORA_META)),
        (CLOUD_FILE, lambda: scene.set_clouds(CLOUD_FILE)),
    ]
    next_tle_check = 0.0
    start_real = time.time()
    start_mono = time.monotonic()
    frame_dt = 1.0 / args.fps
    shot_at = time.monotonic() + 4 if args.screenshot else None
    stats_frames, stats_t, stats_busy = 0, time.monotonic(), 0.0

    while not glfw.window_should_close(win):
        t_frame = time.monotonic()
        glfw.poll_events()
        now = start_real + (time.time() - start_real) * args.speed

        if click and t_frame >= next_click_check:
            # contrôle rapproché au démarrage, puis toutes les 10 s
            next_click_check = t_frame + (1 if t_frame - start_mono < 10 else 10)
            click.ensure()

        if t_frame >= next_tle_check:
            next_tle_check = t_frame + 60
            try:
                m = TLE_FILE.stat().st_mtime
                if m != tle_mtime:
                    tle_mtime = m
                    scene.set_catalog(Catalog(TLE_FILE))
            except FileNotFoundError:
                pass
            for path, loader in live_sources:
                try:
                    m = path.stat().st_mtime
                    if m != live_mtimes.get(path):
                        live_mtimes[path] = m
                        loader()
                except FileNotFoundError:
                    pass
                except Exception as exc:  # noqa: BLE001
                    print(f"{path.name} illisible : {exc}", flush=True)

        w, h = glfw.get_framebuffer_size(win)
        if (w, h) != (scene.w, scene.h) and w and h:
            scene.w, scene.h = w, h
        ctx.viewport = (0, 0, scene.w, scene.h)
        scene.render(now)
        glfw.swap_buffers(win)

        if shot_at and t_frame >= shot_at:
            data = ctx.screen.read(components=3)
            Image.frombytes("RGB", (scene.w, scene.h), data).transpose(Image.FLIP_TOP_BOTTOM).save(args.screenshot)
            break

        busy = time.monotonic() - t_frame
        if args.stats:
            stats_frames += 1
            stats_busy += busy
            if t_frame - stats_t >= 10:
                print(f"[{args.view}] {stats_frames / (t_frame - stats_t):.1f} img/s, "
                      f"{stats_busy / stats_frames * 1000:.1f} ms/img", flush=True)
                stats_frames, stats_t, stats_busy = 0, t_frame, 0.0
        delay = frame_dt - busy
        if delay > 0:
            time.sleep(delay)
    glfw.terminate()


if __name__ == "__main__":
    os.nice(5)
    main()
