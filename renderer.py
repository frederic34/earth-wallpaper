#!/usr/bin/env python3
"""Moteur de rendu OpenGL d'une vue « Terre + satellites » sur un écran.

Lancé par earth_wallpaper.py (un processus par écran). Peut aussi s'utiliser
seul pour tester :  renderer.py --windowed --view hero
"""

import argparse
import json
import math
import os
import random
import time
from pathlib import Path

import glfw
import moderngl
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from sgp4.api import Satrec, SatrecArray

ROOT = Path(__file__).resolve().parent
TEXTURES = ROOT / "assets" / "textures"
TLE_FILE = ROOT / "data" / "active.tle"
QUAKE_FILE = ROOT / "data" / "quakes.json"
AURORA_PNG = ROOT / "data" / "aurora.png"
AURORA_META = ROOT / "data" / "aurora.json"
CLOUD_FILE = ROOT / "data" / "clouds.jpg"
PLANE_FILE = ROOT / "data" / "planes.json"
CAPITALS_FILE = ROOT / "assets" / "capitals.json"
FLAGS = ROOT / "assets" / "flags"
ICAO_FILE = ROOT / "assets" / "icao_ranges.json"
BORDERS_FILE = ROOT / "assets" / "borders.npz"     # contours des pays (tools/build_borders.py)
FONT = "/usr/share/fonts/truetype/ubuntu/Ubuntu-L.ttf"
FONT_REG = "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf"

R_EARTH = 6371.0
STEP = 2.0                      # secondes entre deux calculs SGP4 (interpolés)
STATIONS = {25544: "ISS", 48274: "TIANGONG"}
# Télescopes spatiaux en orbite terrestre (NORAD : nom, domaine, agence et année de lancement).
# James Webb, Euclid ou Gaia sont au point L2, à 1,5 million de km : hors de la scène.
TELESCOPES = {
    20580: ("Hubble", "visible et ultraviolet", "NASA · ESA · 1990"),
    25867: ("Chandra", "rayons X", "NASA · 1999"),
    33053: ("Fermi", "rayons gamma", "NASA · 2008"),
    38358: ("NuSTAR", "rayons X durs", "NASA · 2012"),
    39089: ("NEOSSat", "astéroïdes géocroiseurs", "Agence spatiale canadienne · 2013"),
    40930: ("AstroSat", "ultraviolet et rayons X", "ISRO · 2015"),
    42758: ("Insight-HXMT", "rayons X durs", "CNSA · 2017"),
    44874: ("CHEOPS", "exoplanètes", "ESA · 2019"),
    49954: ("IXPE", "polarimétrie X", "NASA · ASI · 2021"),
    54029: ("ASO-S", "observatoire solaire", "CAS · 2022"),
    57800: ("XRISM", "spectroscopie X", "JAXA · NASA · 2023"),
    58694: ("XPoSat", "polarimétrie X", "ISRO · 2024"),
    58753: ("Einstein Probe", "sursauts X", "CAS · ESA · 2024"),
    60089: ("SVOM", "sursauts gamma", "CNES · CNSA · 2024"),
    63178: ("PUNCH NFI", "couronne solaire", "NASA · 2025"),
    63179: ("PUNCH WFI 1", "vent solaire", "NASA · 2025"),
    63180: ("PUNCH WFI 3", "vent solaire", "NASA · 2025"),
    63181: ("PUNCH WFI 2", "vent solaire", "NASA · 2025"),
    63182: ("SPHEREx", "infrarouge, ciel entier", "NASA · 2025"),
}
# Objets nommés à l'écran, avec leur trace
LABELLED = {**STATIONS, 20580: "HUBBLE"}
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
    "telescope": ((0.62, 1.0, 0.40), 2.4, "télescopes"),
}
CONSTELLATION_LEO = ((0.35, 1.0, 0.8), 1.0)   # OneWeb, Kuiper
# visite : catégorie de satellite tirée (poids), et son nom dans la légende
SAT_PICK = {"station": 0.08, "starlink": 0.27, "leo": 0.3, "meo": 0.13, "geo": 0.12, "heo": 0.1}
SAT_KIND = {"station": "station spatiale", "starlink": "Starlink", "leo": "orbite basse",
            "meo": "orbite moyenne", "geo": "géostationnaire", "heo": "orbite elliptique",
            "telescope": "télescope spatial"}
QUAKE_COLOR = (1.0, 0.32, 0.10)
AURORA_COLOR = (0.25, 1.0, 0.55)
PLANE_COLOR = (1.0, 0.90, 0.72)
PLANE_GAIN = 0.55               # trafic dense (Europe) : éviter une tache blanche
PLANE_TRAIL = 600.0             # traînée : les 10 dernières minutes de vol
PLANE_MAX_AGE = 3600.0          # sans nouvelles données, un avion s'efface au bout d'une heure
# Deux couches d'aurore : verte (oxygène, ~110 km) puis rouge plus haut (~250 km)
AURORA_TOP, AURORA_BOTTOM = 1.0 + 330 / 6371, 1.0 + 88 / 6371   # tranche où brillent les aurores
AURORA_GAIN = 0.009             # émission par km de trajet (avant saturation douce)
QUAKE_WINDOW = 7 * 86400        # séismes affichés : la dernière semaine
QUAKE_LABEL_MAG = 5.5           # nom affiché (vue principale) au-delà, pendant 48 h
TOUR_DWELL = 24.0               # visite des capitales : secondes passées sur chacune
TOUR_NEAR = 2.75                # distance de la caméra au centre de la Terre (rayons), au-dessus d'une capitale
TOUR_FAR = 5.4                  # recul maximal pendant un long trajet (Terre entière)
TOUR_PUSH = 0.09                # lent rapprochement pendant l'arrêt (part de la hauteur)
TOUR_VEHICLE = 0.25             # part des étapes consacrées à un avion ou un satellite
TOUR_PICK = {"avion": 0.4, "satellite": 0.4, "telescope": 0.2, "lune": 0.12}  # répartition de ces étapes
TOUR_VEHICLES = ("avion", "satellite", "telescope", "iss", "tiangong", "hubble", "lune")
TOUR_TILT = 14 * math.pi / 180  # vue légèrement oblique, depuis le sud
TOUR_FPS = 30                   # cadence pendant les trajets (fluidité), sinon --fps
BORDER_COLOR = (1.0, 0.86, 0.55)  # contour du pays visité : or pâle
BORDER_DRAW = 2.5               # secondes pour tracer le contour à l'arrivée
MOON_RADIUS = 1737.4 / 6371     # rayons terrestres
MOON_FLY = 11.0                 # trajet vers la Lune ou retour (s)
MOON_BUMP = 95.0                # recul en milieu de trajet : la Terre et la Lune dans le cadre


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
    if np.linalg.norm(s) < 1e-6:                 # regard vertical : autre « haut »
        s = np.cross(f, np.array([0.0, 0.0, 1.0]))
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


def _sun_lambda(n):
    """Longitude écliptique du Soleil (radians), n jours après J2000."""
    L = (280.460 + 0.9856474 * n) * DEG
    g = (357.528 + 0.9856003 * n) * DEG
    return L + (1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) * DEG


def _ecliptic(lam, beta, n):
    """Direction écliptique -> repère de rendu (ECI x,y,z -> x,z,-y)."""
    eps = (23.439 - 0.0000004 * n) * DEG
    cb = math.cos(beta)
    x, y0, z0 = cb * math.cos(lam), cb * math.sin(lam), math.sin(beta)
    y = math.cos(eps) * y0 - math.sin(eps) * z0
    z = math.sin(eps) * y0 + math.cos(eps) * z0
    return np.array([x, z, -y])


def sun_direction(t):
    """Direction du Soleil dans le repère de rendu (ECI x,y,z -> x,z,-y)."""
    n = julian(t) - 2451545.0
    v = _ecliptic(_sun_lambda(n), 0.0, n).astype("f4")
    return v / np.linalg.norm(v)


def moon_ecliptic(t):
    """Longitude, latitude écliptiques (radians, équinoxe de la date) et distance
    (rayons terrestres) de la Lune.

    Orbite képlérienne et ses 12 + 5 + 2 principales perturbations (méthode de
    P. Schlyter) : ~2' près, les éclipses tombent à quelques minutes près.
    """
    d = julian(t) - 2451543.5
    N = (125.1228 - 0.0529538083 * d) * DEG              # nœud ascendant
    inc = 5.1454 * DEG
    w = (318.0634 + 0.1643573223 * d) * DEG              # argument du périgée
    a, e = 60.2666, 0.054900
    M = (115.3654 + 13.0649929509 * d) % 360 * DEG       # anomalie moyenne
    ws = (282.9404 + 4.70935e-5 * d) * DEG
    Ms = (356.0470 + 0.9856002585 * d) % 360 * DEG       # anomalie moyenne du Soleil
    E = M + e * math.sin(M) * (1 + e * math.cos(M))
    for _ in range(4):
        E -= (E - e * math.sin(E) - M) / (1 - e * math.cos(E))
    xv, yv = a * (math.cos(E) - e), a * math.sqrt(1 - e * e) * math.sin(E)
    v, r = math.atan2(yv, xv), math.hypot(xv, yv)
    vw = v + w
    xh = r * (math.cos(N) * math.cos(vw) - math.sin(N) * math.sin(vw) * math.cos(inc))
    yh = r * (math.sin(N) * math.cos(vw) + math.cos(N) * math.sin(vw) * math.cos(inc))
    zh = r * math.sin(vw) * math.sin(inc)
    lon, lat = math.atan2(yh, xh), math.atan2(zh, math.hypot(xh, yh))
    Lm = M + w + N
    D, F = Lm - Ms - ws, Lm - N                          # élongation moyenne, argument de latitude
    lon += DEG * (-1.274 * math.sin(M - 2 * D) + 0.658 * math.sin(2 * D) - 0.186 * math.sin(Ms)
                  - 0.059 * math.sin(2 * M - 2 * D) - 0.057 * math.sin(M - 2 * D + Ms)
                  + 0.053 * math.sin(M + 2 * D) + 0.046 * math.sin(2 * D - Ms) + 0.041 * math.sin(M - Ms)
                  - 0.035 * math.sin(D) - 0.031 * math.sin(M + Ms) - 0.015 * math.sin(2 * F - 2 * D)
                  + 0.011 * math.sin(M - 4 * D))
    lat += DEG * (-0.173 * math.sin(F - 2 * D) - 0.055 * math.sin(M - F - 2 * D)
                  - 0.046 * math.sin(M + F - 2 * D) + 0.033 * math.sin(F + 2 * D) + 0.017 * math.sin(2 * M + F))
    r += -0.58 * math.cos(M - 2 * D) - 0.46 * math.cos(2 * D)
    return lon, lat, r


def moon_position(t):
    """Centre de la Lune dans le repère de rendu, en rayons terrestres."""
    lam, beta, r = moon_ecliptic(t)
    return _ecliptic(lam, beta, julian(t) - 2451545.0) * r


def moon_phase(t):
    """Fraction éclairée, croissante ou non, et âge (jours depuis la nouvelle lune)."""
    lam, beta, _ = moon_ecliptic(t)
    d = (lam - _sun_lambda(julian(t) - 2451545.0)) % (2 * math.pi)
    elong = math.acos(math.cos(beta) * math.cos(d))
    return (1 - math.cos(elong)) / 2, d < math.pi, d / (2 * math.pi) * 29.530589


def moon_model(t):
    """Matrice modèle de la Lune : face visible tournée vers la Terre, pôle vers le nord de l'écliptique."""
    m = moon_position(t)
    x = -m / np.linalg.norm(m)                          # longitude 0 face à la Terre
    eps = 23.439 * DEG
    y = np.array([0.0, math.cos(eps), math.sin(eps)])   # pôle de l'écliptique (à 1,5° près)
    y = y - (y @ x) * x
    y /= np.linalg.norm(y)
    out = np.identity(4)
    out[:3, 0], out[:3, 1], out[:3, 2] = x * MOON_RADIUS, y * MOON_RADIUS, np.cross(x, y) * MOON_RADIUS
    out[:3, 3] = m
    return out.astype("f4"), m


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
uniform vec3 uSun, uCam, uMoon; uniform float uCloudShift, uLiveClouds, uMoonR;
in vec2 vUv; in vec3 vN; in vec3 vP;
out vec4 fragColor;

// Part du disque solaire cachée par la Lune, vue de ce point (éclipse de Soleil)
float eclipse(vec3 p) {
    vec3 dm = uMoon - p;
    float dist = length(dm);
    dm /= dist;
    if (dot(dm, uSun) <= 0.0) return 0.0;
    float sep = length(cross(dm, uSun));
    float as = 0.00465, am = uMoonR / dist;
    float part = clamp((as + am - sep) / (2.0 * min(as, am)), 0.0, 1.0);
    return part * part * (3.0 - 2.0 * part) * min(1.0, am * am / (as * as));
}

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
    dayCol *= 1.0 - 0.985 * eclipse(vP);

    vec3 lights = night * night * 1.6 * (1.0 - 0.75 * cloud);
    vec3 col = mix(lights, dayCol, dayMix);

    float fres = pow(1.0 - max(dot(n, v), 0.0), 3.0);
    col += vec3(0.30, 0.58, 1.0) * fres * smoothstep(0.0, 0.3, mu)
         + vec3(1.0, 0.42, 0.15) * fres * exp(-pow(mu / 0.07, 2.0)) * 0.55;
    col = mix(col, vec3(0.30, 0.55, 1.0) * light, 0.18 * fres);

    fragColor = vec4(pow(clamp(col, 0.0, 1.0), vec3(1.0 / 2.2)), 1.0);
}
"""

MOON_VS = """
#version 330
uniform mat4 uProj, uView, uModel;
in vec3 in_pos; in vec2 in_uv;
out vec2 vUv; out vec3 vL; out vec3 vP;
void main() {
    vUv = in_uv;
    vL = in_pos;
    vec4 wp = uModel * vec4(in_pos, 1.0);
    vP = wp.xyz;
    gl_Position = uProj * uView * wp;
}
"""

MOON_FS = """
#version 330
uniform sampler2D colorMap, normalMap;
uniform mat4 uModel;
uniform vec3 uSun, uCam;
in vec2 vUv; in vec3 vL; in vec3 vP;
out vec4 fragColor;
void main() {
    vec3 lp = normalize(vL);
    vec3 east = normalize(vec3(lp.z, 0.0, -lp.x) + vec3(0.0, 0.0, 1e-5));
    vec3 north = cross(lp, east);
    vec3 t = texture(normalMap, vUv).xyz * 2.0 - 1.0;
    mat3 R = mat3(normalize(uModel[0].xyz), normalize(uModel[1].xyz), normalize(uModel[2].xyz));
    vec3 n = normalize(R * (t.x * east + t.y * north + t.z * lp));
    vec3 ng = R * lp;
    vec3 v = normalize(uCam - vP);
    float mu0 = max(dot(n, uSun), 0.0) * smoothstep(-0.02, 0.04, dot(ng, uSun));
    float mu = max(dot(n, v), 0.0);
    // Lommel-Seeliger (pleine lune uniforme, sans assombrissement au bord) mêlé de Lambert
    float lit = mix(mu0, 2.0 * mu0 / (mu0 + mu + 1e-3), 0.6);

    // ombre de la Terre (éclipse de Lune) : pénombre puis ombre rouge
    float s = dot(vP, uSun);
    float d = length(vP - s * uSun);
    float umbra = 1.02 + s * 0.00465, pen = 1.02 - s * 0.00465;     // s < 0 derrière la Terre
    float sh = s < 0.0 ? smoothstep(umbra - 0.04, pen, d) : 1.0;
    vec3 shadow = mix(vec3(0.075, 0.022, 0.008), vec3(1.0), sh);

    // lumière cendrée : la Terre éclairée vue de la Lune
    vec3 toE = normalize(-vP);
    float earthPhase = 0.5 + 0.5 * dot(toE, -uSun);
    vec3 ashen = vec3(0.55, 0.68, 1.0) * 0.012 * earthPhase * max(dot(ng, toE), 0.0);

    vec3 alb = pow(texture(colorMap, vUv).rgb, vec3(2.2));
    vec3 col = alb * (1.35 * lit * shadow + ashen);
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
uniform float uT, uScale, uFade; uniform vec3 uSun;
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
    vColor = in_color * mix(0.16, 1.0, lit) * dim * uFade * step(0.5, length(p));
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

# Contour d'un pays : segments élargis en rubans à l'écran (épaisseur en pixels, bords
# lissés), tracés progressivement le long de chaque anneau (in_s de 0 à 1).
BORDER_VS = """
#version 330
uniform mat4 uProj, uView, uModel;
uniform vec3 uSun;
in vec3 in_pos; in float in_s;
out float gS; out float gLight;
void main() {
    vec4 wp = uModel * vec4(in_pos, 1.0);
    gS = in_s;
    gLight = smoothstep(-0.2, 0.15, dot(normalize(wp.xyz), uSun));
    gl_Position = uProj * uView * wp;
}
"""

BORDER_GS = """
#version 330
layout(lines) in;
layout(triangle_strip, max_vertices = 4) out;
uniform vec2 uViewport;
uniform float uWidth;
in float gS[]; in float gLight[];
out float vS; out float vLight; out float vAcross;
void main() {
    vec4 a = gl_in[0].gl_Position, b = gl_in[1].gl_Position;
    if (a.w <= 0.0 || b.w <= 0.0) return;
    vec2 half_vp = 0.5 * uViewport;
    vec2 d = (b.xy / b.w - a.xy / a.w) * half_vp;            // en pixels
    float len = length(d);
    d = len > 1e-4 ? d / len : vec2(1.0, 0.0);
    float hw = 0.5 * uWidth + 1.0;                            // +1 px pour l'anticrénelage
    vec2 n = vec2(-d.y, d.x) * hw / half_vp;
    vec2 e = d * 0.5 * uWidth / half_vp;                      // prolonge un peu : jointures pleines
    vec4 p[2] = vec4[2](a, b);
    for (int i = 0; i < 2; i++) {
        float side = i == 0 ? -1.0 : 1.0;
        for (int j = 0; j < 2; j++) {
            float across = j == 0 ? -1.0 : 1.0;
            vec2 off = n * across + e * side;
            gl_Position = vec4(p[i].xy + off * p[i].w, p[i].zw);
            vS = gS[i]; vLight = gLight[i]; vAcross = across;
            EmitVertex();
        }
    }
    EndPrimitive();
}
"""

BORDER_FS = """
#version 330
uniform vec3 uColor;
uniform float uAlpha, uWidth, uReveal, uSoft;
in float vS; in float vLight; in float vAcross;
out vec4 fragColor;
void main() {
    if (vS > uReveal) discard;
    float hw = 0.5 * uWidth + 1.0;
    float d = abs(vAcross) * hw;
    float core = clamp(0.5 * uWidth + 0.5 - d, 0.0, 1.0);
    float glow = pow(max(1.0 - d / hw, 0.0), 2.0);
    float a = mix(core, glow, uSoft) * uAlpha * mix(0.55, 1.0, vLight);
    fragColor = vec4(uColor * a, a);
}
"""

AURORA_VS = """
#version 330
uniform mat4 uProj, uView, uModel; uniform float uTop;
in vec3 in_pos;
out vec3 vW;
void main() {
    vec4 wp = uModel * vec4(in_pos * uTop, 1.0);
    vW = wp.xyz;
    gl_Position = uProj * uView * wp;
}
"""

# Aurores en volume : pour chaque pixel, on parcourt le rayon de vue dans la tranche
# d'atmosphère où elles brillent (uBottom..uTop) et on cumule l'émission.
#  - enveloppe : probabilité OVATION (carte 360×181) ;
#  - rideaux : arcs fins allongés le long de l'ovale (latitude ondulée), parcourus de
#    rayons verticaux qui dérivent : vus d'en haut, des lignes ; vus de biais, des draperies ;
#  - hauteur : bord inférieur net vers 100 km, vert (557,7 nm) jusqu'à ~200 km,
#    rouge diffus (630 nm) au-dessus, frange rose à la base des rideaux.
AURORA_FS = """
#version 330
uniform sampler2D auroraMap;
uniform mat4 uModel;
uniform vec3 uSun, uCam;
uniform float uTime, uGain, uTop, uBottom;
in vec3 vW;
out vec4 fragColor;
const float PI = 3.14159265;
const float RE = 6371.0;
const vec3 GREEN = vec3(0.22, 1.0, 0.45);
const vec3 RED = vec3(1.0, 0.16, 0.30);
const vec3 PINK = vec3(0.95, 0.28, 0.75);
float hash(float n) { return fract(sin(n * 12.9898) * 43758.5453); }
// bruit 1D périodique (période p, entière) : pas de couture à ±180°
float noise(float x, float p) {
    float i = floor(x), f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(hash(mod(i, p)), hash(mod(i + 1.0, p)), f);
}
vec2 mapUv(vec3 q) {
    float lat = asin(clamp(q.y, -1.0, 1.0));
    float lon = atan(-q.z, q.x);
    return vec2(fract(lon / (2.0 * PI) + 0.5 / 360.0), (degrees(lat) + 90.5) / 181.0);
}
void main() {
    mat3 toLocal = transpose(mat3(uModel));
    vec3 d = normalize(vW - uCam);
    // segment du rayon dans la tranche : de l'entrée (vW) à la sortie, ou au plancher
    float b = dot(vW, d);
    float tEnd = -2.0 * b;
    float disc = b * b - (dot(vW, vW) - uBottom * uBottom);
    if (disc > 0.0) {
        float tIn = -b - sqrt(disc);
        if (tIn > 0.0) tEnd = min(tEnd, tIn);
    }
    if (tEnd <= 0.0) discard;
    // sortie rapide loin de l'ovale (niveau de mipmap flou = voisinage)
    vec3 pm = vW + d * tEnd * 0.5, pe = vW + d * tEnd;
    float env = textureLod(auroraMap, mapUv(toLocal * normalize(vW)), 3.0).r
              + textureLod(auroraMap, mapUv(toLocal * normalize(pm)), 3.0).r
              + textureLod(auroraMap, mapUv(toLocal * normalize(pe)), 3.0).r;
    if (env < 0.006) discard;

    int n = int(clamp(tEnd / 0.0025, 8.0, 64.0));
    float dt = tEnd / float(n);
    float jit = hash(dot(gl_FragCoord.xy, vec2(1.0, 57.0)));
    vec3 acc = vec3(0.0);
    for (int i = 0; i < n; i++) {
        vec3 pw = vW + d * (dt * (float(i) + jit));
        float r = length(pw);
        float h = (r - 1.0) * RE;                       // altitude, km
        vec3 q = toLocal * (pw / r);
        float latd = degrees(asin(clamp(q.y, -1.0, 1.0)));
        float lon = atan(-q.z, q.x);
        float prob = textureLod(auroraMap, vec2(fract(lon / (2.0 * PI) + 0.5 / 360.0), (latd + 90.5) / 181.0), 0.0).r * 100.0;
        float a = smoothstep(1.5, 20.0, prob) * (0.6 + prob / 40.0);
        if (a < 0.001) continue;
        float L = degrees(lon) + 180.0;                 // 0..360
        // arcs : rideaux minces le long de l'ovale, ondulés, qui se déplacent lentement
        float warp = 0.7 * noise(L * 0.05 + uTime * 0.0021, 18.0)
                   + 0.25 * noise(L * 0.15 - uTime * 0.0043, 54.0);
        float s1 = abs(latd) * 0.3 + warp;
        float s2 = abs(latd) * 0.55 - 0.7 * warp + 0.37;
        // chaque arc a sa propre intensité, qui varie le long de l'ovale : des rideaux qui
        // s'allument et s'éteignent par endroits plutôt que des anneaux réguliers
        float k1 = floor(s1), k2 = floor(s2);
        float b1 = smoothstep(0.25, 0.75, noise(L * 0.05 + 13.0 * hash(k1) + uTime * 0.004, 18.0));
        float b2 = smoothstep(0.45, 0.9, noise(L * 0.05 + 7.0 * hash(k2 + 31.0) - uTime * 0.006, 18.0));
        float arc = max(b1 * exp(-pow((fract(s1) - 0.5) / 0.06, 2.0)),
                        0.6 * b2 * exp(-pow((fract(s2) - 0.5) / 0.07, 2.0)));
        // rayons verticaux : scintillent et glissent le long des rideaux
        float rays = 0.35 + 0.9 * pow(noise(L * 1.5 + uTime * 0.11, 540.0), 2.0)
                   + 0.7 * pow(noise(L * 4.0 - uTime * 0.29, 1440.0), 3.0);
        float curtain = 0.15 + 1.7 * arc * rays;
        // profil vertical
        float h0 = 97.0 + 12.0 * noise(L * 0.15 + uTime * 0.008, 54.0);
        float green = smoothstep(h0 - 3.0, h0 + 5.0, h) * exp(-max(h - h0 - 5.0, 0.0) / 34.0);
        float red = smoothstep(160.0, 230.0, h) * exp(-max(h - 230.0, 0.0) / 55.0);
        float fringe = exp(-pow((h - h0) / 3.5, 2.0));
        float night = mix(0.06, 1.0, smoothstep(0.15, -0.12, dot(pw / r, uSun)));
        acc += night * a * (GREEN * green * curtain
                            + RED * red * (0.3 + 0.7 * arc) * 0.13 * smoothstep(5.0, 40.0, prob)
                            + PINK * fringe * arc * rays * 0.25 * smoothstep(30.0, 70.0, prob));
    }
    acc *= dt * RE * uGain;                             // émission intégrée sur la longueur (km)
    fragColor = vec4(1.0 - exp(-acc), 1.0);             // saturation douce
}
"""

PLANE_VS = """
#version 330
uniform mat4 uProj, uView, uModel; uniform float uNow, uScale, uTrail;
in vec3 in_p; in vec3 in_u; in float in_alt; in float in_speed; in float in_t0; in float in_k;
out float vA;
const float R = 6371000.0;
void main() {
    float age = uNow - in_t0;
    // estime : l'avion poursuit son grand cercle à vitesse constante
    float th = in_speed * (age - in_k * uTrail) / R;
    vec3 p = (in_p * cos(th) + in_u * sin(th)) * (1.003 + in_alt / R);
    vec4 mv = uView * uModel * vec4(p, 1.0);
    gl_Position = uProj * mv;
    gl_PointSize = clamp(1.9 * uScale * 6.0 / -mv.z, 1.3, 2.4);
    float fade = 1.0 - smoothstep(2700.0, 3600.0, age);
    vA = fade * (1.0 - in_k) * step(age, 3600.0);
}
"""

PLANE_FS = """
#version 330
uniform vec3 uColor; uniform float uPoint;
in float vA;
out vec4 fragColor;
void main() {
    float a = vA;
    if (uPoint > 0.5) a *= smoothstep(1.0, 0.3, length(gl_PointCoord - 0.5) * 2.0);
    fragColor = vec4(uColor * a, 1.0);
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
uniform float uAlpha;
in vec2 vUv;
out vec4 fragColor;
void main() { fragColor = texture(tex, vUv) * uAlpha; }   // alpha prémultiplié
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
    if norad in TELESCOPES:
        return "telescope", None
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
        sats, colors, sizes, cats, stations, names, norads = [], [], [], [], [], [], []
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
            if norad in LABELLED:
                stations.append((len(sats), LABELLED[norad], sat))
            sats.append(sat)
            names.append(name)
            norads.append(norad)
            colors.append(color)
            sizes.append(size)
            cats.append(cat)
        self.array = SatrecArray(sats)
        self.count = len(sats)
        self.colors = np.array(colors, dtype="f4")
        self.sizes = np.array(sizes, dtype="f4")
        self.counts = {k: cats.count(k) for k in STYLES}
        self.stations = stations
        self.sats, self.names, self.norads, self.cats = sats, names, norads, cats

    @staticmethod
    def state(sat, t):
        """Position (rayons terrestres, repère du rendu) et vitesse (km/s) d'un satellite, ou None."""
        jd = julian(t)
        e, r, v = sat.sgp4(math.floor(jd), jd - math.floor(jd))
        if e != 0:
            return None
        return np.array([r[0], r[2], -r[1]]) / R_EARTH, float(np.linalg.norm(v))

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


def load_planes(path):
    """Avions en vol : tableau (lat, lon, alt m, cap °, vitesse m/s, t) et identités (adresse OACI, indicatif, type)."""
    d = json.loads(path.read_text())
    rows = np.array(d["planes"], dtype="f8").reshape(-1, 6)
    ids = d.get("ids") or [["", "", ""]] * len(rows)
    return rows, ids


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
# Visite des capitales (vue principale)
# ---------------------------------------------------------------------------
def _smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * x * (x * (x * 6 - 15) + 10)


def _latlon(v):
    """Latitude, longitude (degrés) et rayon d'une position, dans le repère du rendu."""
    r = float(np.linalg.norm(v))
    return (math.degrees(math.asin(min(max(v[1] / r, -1.0), 1.0))),
            math.degrees(math.atan2(-v[2], v[0])), r)


class Stop:
    """Une étape de la visite : un point à survoler (fixe ou mobile) et sa légende."""

    def __init__(self, key, pos, title, subtitle, detail, flag=None, dot=None,
                 h=TOUR_NEAR - 1, tilt=TOUR_TILT, view=None, radius=0.0):
        self.key, self.pos = key, pos          # pos(now, rot) -> position (rayons terrestres)
        self.title, self.subtitle, self.detail = title, subtitle, detail
        self.flag, self.dot = flag, dot        # code pays du drapeau, ou couleur d'une pastille
        self.h, self.tilt = h, tilt            # hauteur de la caméra au-dessus du point, inclinaison
        self.view = view                       # view(now) -> (œil, point visé) : cadrage propre (Lune)
        self.radius = radius                   # rayon de l'objet visé : légende posée à côté


def _slerp(a, b, s):
    """Rotation progressive du vecteur unitaire a vers b (passe par un côté quelconque s'ils sont opposés)."""
    axis = np.cross(a, b)
    n = np.linalg.norm(axis)
    ang = math.atan2(n, a @ b)
    if n < 1e-6:
        if a @ b > 0:
            return a
        axis = np.cross(a, [0.0, 1.0, 0.0])
        axis = axis if np.linalg.norm(axis) > 1e-6 else np.cross(a, [1.0, 0.0, 0.0])
        n = np.linalg.norm(axis)
    k = axis / n
    th = ang * s
    return a * math.cos(th) + np.cross(k, a) * math.sin(th) + k * (k @ a) * (1 - math.cos(th))


def _coords(lat, lon):
    return (f"{abs(lat):.2f}° {'N' if lat >= 0 else 'S'} · "
            f"{abs(lon):.2f}° {'E' if lon >= 0 else 'O'}").replace(".", ",")


class CapitalTour:
    """Vol d'une capitale à l'autre, dans un ordre aléatoire qui passe par tous les pays.

    Chaque étape : un trajet (4 à 8,5 s selon la distance, avec un recul d'autant
    plus grand que le saut est long), puis un arrêt de TOUR_DWELL secondes. De temps
    en temps (TOUR_VEHICLE), l'étape est un avion ou un satellite tiré au hasard,
    que la caméra suit. Le trajet interpole latitude et longitude séparément plutôt
    que de suivre le grand cercle : il ne survole jamais un pôle, où « le nord en
    haut » basculerait.
    """

    def __init__(self, start=None, vehicles=None):
        countries = json.loads(CAPITALS_FILE.read_text(encoding="utf-8"))
        self.country = {c["cc"]: c["country"] for c in countries}     # aussi pour les avions
        self.caps = [c for c in countries if c.get("tour", True)]       # « tour »: false : hors visite
        for c in self.caps:
            c["p"] = surface_point(c["lat"], c["lon"])
        self.vehicles = vehicles               # vehicles(now, kind) -> Stop ou None
        self.first = start
        self.order = []
        self.cur = self.prev = None
        self.t0 = None
        self.fly = 6.0
        self.flying = True
        self.alpha = 0.0
        self.dwell = -1.0                      # secondes depuis l'arrivée (-1 en vol)
        self.target = None

    def _capital(self, i):
        c = self.caps[i]
        p = c["p"]
        return Stop(c["cc"], lambda now, rot: rot @ p, c["capital"], c["country"].upper(),
                    _coords(c["lat"], c["lon"]), flag=c["cc"])

    def _next(self, now, first=None):
        if first in TOUR_VEHICLES and self.vehicles:
            stop = self.vehicles(now, first)
            if stop:
                return stop
        elif first:
            for i, c in enumerate(self.caps):
                if c["cc"] == first.lower():
                    return self._capital(i)
            print(f"capitale inconnue : {first}", flush=True)
        elif self.vehicles and random.random() < TOUR_VEHICLE:
            stop = self.vehicles(now, None)
            if stop:
                return stop
        if not self.order:
            self.order = random.sample(range(len(self.caps)), len(self.caps))
        return self._capital(self.order.pop())

    @property
    def capital(self):
        return self.cur

    def _advance(self, t, now, rot):
        if self.t0 is None:
            self.t0, self.cur = t, self._next(now, self.first)
        if t - self.t0 > 3 * (self.fly + TOUR_DWELL):   # retour de veille : repartir de là
            self.t0 = t - self.fly - TOUR_DWELL
        while t - self.t0 >= self.fly + TOUR_DWELL:
            self.t0 += self.fly + TOUR_DWELL
            self.prev, self.cur = self.cur, self._next(now)
            if self.cur.key == self.prev.key:            # nouveau tirage qui repartirait sur place
                self.cur = self._next(now)
            la0, lo0, _ = _latlon(self.prev.pos(now, rot))
            la1, lo1, _ = _latlon(self.cur.pos(now, rot))
            ang = math.acos(min(max(math.sin(la0 * DEG) * math.sin(la1 * DEG) + math.cos(la0 * DEG)
                                    * math.cos(la1 * DEG) * math.cos((lo1 - lo0) * DEG), -1.0), 1.0))
            dlon = abs((lo1 - lo0 + 180) % 360 - 180) * DEG
            self.fly = 4.0 + 4.5 * max(ang, 0.7 * dlon) / math.pi      # 4 à 8,5 s
            if self.cur.view or self.prev.view:
                self.fly = MOON_FLY

    def camera(self, t, now, rot):
        """Œil et point visé, pour l'instant t (horloge murale), now (temps simulé) et la rotation de la Terre."""
        self._advance(t, now, rot)
        u = t - self.t0
        cur, prev = self.cur, self.prev
        self.target = cur.pos(now, rot)
        la1, lo1, r1 = _latlon(self.target)
        self.flying = u < self.fly
        if cur.view or (self.flying and prev is not None and prev.view):
            return self._far(u, now, rot)
        if self.flying:
            s = _smooth(u / self.fly)
            if prev is None:
                lat, lon, r, tilt = la1, lo1, r1, cur.tilt
                e = TOUR_FAR + (r1 + cur.h - TOUR_FAR) * s
            else:
                la0, lo0, r0 = _latlon(prev.pos(now, rot))
                dlon = (lo1 - lo0 + 180) % 360 - 180
                lat, lon, r = la0 + (la1 - la0) * s, lo0 + dlon * s, r0 + (r1 - r0) * s
                tilt = prev.tilt + (cur.tilt - prev.tilt) * s
                ang = math.acos(min(max(math.sin(la0 * DEG) * math.sin(la1 * DEG) + math.cos(la0 * DEG)
                                        * math.cos(la1 * DEG) * math.cos(dlon * DEG), -1.0), 1.0))
                e0, e1 = r0 + prev.h * (1 - TOUR_PUSH), r1 + cur.h
                bump = max(0.0, TOUR_FAR - (e0 + e1) / 2) * min(1.0, ang / (math.pi / 2)) ** 0.8
                e = e0 + (e1 - e0) * s + bump * math.sin(math.pi * s)
            self.alpha, self.dwell = 0.0, -1.0
        else:
            self.dwell = u - self.fly
            w = (u - self.fly) / TOUR_DWELL
            lat, lon, r, tilt = la1, lo1, r1, cur.tilt
            e = r1 + cur.h * (1 - TOUR_PUSH * w)
            self.alpha = _smooth((u - self.fly) / 1.5) * _smooth((self.fly + TOUR_DWELL - u) / 1.2)
        d = surface_point(lat, lon)
        south = d[1] * d - np.array([0.0, 1.0, 0.0])
        n = np.linalg.norm(south)
        south = south / n if n > 1e-6 else np.array([0.0, 0.0, 1.0])
        eye = (d * math.cos(tilt) + south * math.sin(tilt)) * e
        return eye, d * r

    def _pose(self, stop, now, rot, w):
        """Œil et point visé à l'arrêt sur stop, w = avancement de l'arrêt (0 à 1)."""
        if stop.view:
            eye, target = stop.view(now)
            return target + (eye - target) * (1 - TOUR_PUSH * w), target
        p = stop.pos(now, rot)
        d = p / np.linalg.norm(p)
        south = d[1] * d - np.array([0.0, 1.0, 0.0])
        n = np.linalg.norm(south)
        south = south / n if n > 1e-6 else np.array([0.0, 0.0, 1.0])
        e = np.linalg.norm(p) + stop.h * (1 - TOUR_PUSH * w)
        return (d * math.cos(stop.tilt) + south * math.sin(stop.tilt)) * e, p

    def _far(self, u, now, rot):
        """Arrêt sur la Lune, et trajets qui y mènent ou en reviennent : la caméra recule
        jusqu'à voir la Terre et la Lune ensemble, tourne, puis s'approche de l'autre."""
        cur, prev = self.cur, self.prev
        e1, t1 = self._pose(cur, now, rot, 0.0)
        if not self.flying:
            self.dwell = u - self.fly
            self.alpha = _smooth((u - self.fly) / 1.5) * _smooth((self.fly + TOUR_DWELL - u) / 1.2)
            eye, target = self._pose(cur, now, rot, (u - self.fly) / TOUR_DWELL)
            self.target = cur.pos(now, rot)
            return eye, target
        self.alpha, self.dwell = 0.0, -1.0
        if prev is None:
            e0, t0 = e1 / np.linalg.norm(e1) * TOUR_FAR, np.zeros(3)
        else:
            e0, t0 = self._pose(prev, now, rot, 1.0)
        s = _smooth(u / self.fly)
        d0, d1 = e0 - t0, e1 - t1
        n0, n1 = np.linalg.norm(d0), np.linalg.norm(d1)
        target = t0 + (t1 - t0) * _smooth(s)          # le point visé part après le recul
        dist = math.exp(math.log(n0) + (math.log(n1) - math.log(n0)) * s) + MOON_BUMP * math.sin(math.pi * s) ** 2
        return target + _slerp(d0 / n0, d1 / n1, s) * dist, target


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
        self.p_border = ctx.program(vertex_shader=BORDER_VS, geometry_shader=BORDER_GS,
                                    fragment_shader=BORDER_FS)
        self.borders, self.border = None, (None, None)
        self.border_pts, self.cap_x = None, None    # points du contour (placement de la légende)
        data, idx = sphere(1.0, 192, 96)
        tri = idx.reshape(-1, 3)
        tri = tri[(np.abs(data[tri, 1]) > 0.5).any(1)]       # calottes au-delà de 30° de latitude
        self.aurora = ctx.vertex_array(self.p_aurora, [(ctx.buffer(data), "3f 2x4", "in_pos")],
                                       ctx.buffer(np.ascontiguousarray(tri.reshape(-1))))
        self.p_aurora["auroraMap"] = 4
        self.tex_aurora, self.kp = None, None
        self.aur_fbo, self.aur_tex = None, None
        self.tex_clouds = None
        self.p_earth["cloudMap"] = 3
        self.quake_corners = ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype="f4"))
        self.quakes, self.quake_vao, self.quake_ref = [], None, 0.0
        self.quake_labels = []
        self.p_plane = ctx.program(vertex_shader=PLANE_VS, fragment_shader=PLANE_FS)
        self.plane_vaos, self.plane_count, self.plane_ref = None, 0, 0.0
        self.plane_cpu, self.icao = None, None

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

        self.p_moon = ctx.program(vertex_shader=MOON_VS, fragment_shader=MOON_FS)
        data, idx = sphere(1.0, 128, 64)
        self.moon = ctx.vertex_array(self.p_moon, [(ctx.buffer(data), "3f 2f", "in_pos", "in_uv")],
                                     ctx.buffer(idx))
        self.tex_moon = self._texture("moon_color_2048.jpg")
        self.tex_moon_n = self._texture("moon_normal_1440.jpg")
        self.p_moon["colorMap"] = 0
        self.p_moon["normalMap"] = 1
        self.p_earth["uMoonR"].value = MOON_RADIUS

        self._make_stars()
        quad = np.array([0, 0, 1, 0, 0, 1, 1, 1], dtype="f4")
        self.quad = ctx.vertex_array(self.p_quad, [(ctx.buffer(quad), "2f", "in_pos")])
        self.p_quad["tex"] = 0

        self.catalog = None
        self.tracks = {}
        self.hud_tex = None
        self.hud_size = (0, 0)
        self.labels = {}

        self.tour = None
        if self.view == "hero" and not args.no_tour:
            try:
                self.tour = CapitalTour(args.capital, self._vehicle)
            except (OSError, ValueError) as exc:
                print(f"visite des capitales désactivée : {exc}", flush=True)
        self.caption, self.caption_cc, self.marker = None, None, None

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
        tex.build_mipmaps()                            # niveaux flous : test « ovale à proximité »
        tex.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR)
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
            tint = (1.0, 0.72, 0.3) if catalog.cats[index] == "station" else catalog.colors[index]
            col = np.array([tuple(c * a for c in tint) for a in
                            (np.arange(TRACK_N + 1) / TRACK_N) ** 2.2 * 0.7], dtype="f4")
            pos_buf = self.ctx.buffer(reserve=(TRACK_N + 1) * 12, dynamic=True)
            vao = self.ctx.vertex_array(self.p_line, [(pos_buf, "3f", "in_pos"),
                                                      (self.ctx.buffer(col), "3f", "in_color")])
            self.tracks[index] = {"name": name, "sat": sat, "buf": pos_buf, "vao": vao,
                                  "pts": None, "next": 0.0}
        self.labels = {name: self._text_texture(name, FONT_REG, 11, (255, 215, 140) if catalog.cats[i] == "station"
                                                else (200, 255, 170), spacing=2)
                       for i, name, _ in catalog.stations} if self.view == "hero" else {}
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

    def set_planes(self, planes, ids=None):
        """Prépare deux tampons : les points (avions) et les segments (traînées)."""
        self.plane_cpu = None
        if self.plane_vaos:
            for vao, buf in self.plane_vaos:
                vao.release()
                buf.release()
            self.plane_vaos = None
        self.plane_count = len(planes)
        self.hud_next = 0.0
        if not len(planes):
            return
        lat, lon = np.radians(planes[:, 0]), np.radians(planes[:, 1])
        trk = np.radians(planes[:, 3])
        cl, sl, co, so = np.cos(lat), np.sin(lat), np.cos(lon), np.sin(lon)
        p = np.stack([cl * co, sl, -cl * so], 1)
        north = np.stack([-sl * co, cl, sl * so], 1)
        east = np.stack([-so, np.zeros_like(so), -co], 1)
        u = north * np.cos(trk)[:, None] + east * np.sin(trk)[:, None]
        self.plane_cpu = (p, u, planes, ids)          # pour la visite : suivre un avion
        self.plane_ref = float(planes[:, 5].max())
        base = np.concatenate([p, u, planes[:, 2:3], planes[:, 4:5], planes[:, 5:6] - self.plane_ref], 1)
        fmt = ("3f 3f 1f 1f 1f 1f", "in_p", "in_u", "in_alt", "in_speed", "in_t0", "in_k")
        heads = np.concatenate([base, np.zeros((len(base), 1))], 1).astype("f4")
        trails = np.empty((len(base) * 2, base.shape[1] + 1), dtype="f4")
        trails[0::2, :-1], trails[0::2, -1] = base, 0.0
        trails[1::2, :-1], trails[1::2, -1] = base, 1.0
        self.plane_vaos = []
        for data in (heads, trails):
            buf = self.ctx.buffer(data.tobytes())
            self.plane_vaos.append((self.ctx.vertex_array(self.p_plane, [(buf, *fmt)]), buf))

    def set_quakes(self, quakes):
        self.quakes = quakes
        if self.quake_vao:
            self.quake_vao.release()
            self.quake_vao = None
        for tex, *_ in self.quake_labels:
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

    # --- visite : contour du pays ----------------------------------------
    def _border_vao(self, cc):
        """Segments (GL_LINES) du contour d'un pays, juste au-dessus du sol, ou None."""
        if self.borders is None:
            try:
                with np.load(BORDERS_FILE) as z:
                    self.borders = {k: z[k] for k in z.files}
                self.borders["index"] = {c: i for i, c in enumerate(self.borders["codes"].tolist())}
            except (OSError, ValueError, KeyError) as exc:
                print(f"contours des pays indisponibles : {exc}", flush=True)
                self.borders = {}
        b = self.borders
        k = b.get("index", {}).get(cc)
        if k is None:
            return None
        rows = []
        for r in range(b["first"][k], b["first"][k + 1]):
            ll = b["pts"][b["rings"][r]:b["rings"][r + 1]].astype("f8") * (180 / 32767)
            a, c = ll[:-1], ll[1:]
            # coupure des anneaux à l'antiméridien (Fidji, Kiribati…) : pas de trait le long de ±180°
            keep = ~((np.abs(a[:, 0]) > 179.9) & (np.abs(c[:, 0]) > 179.9))
            seg = np.hypot(c[:, 0] - a[:, 0], c[:, 1] - a[:, 1])
            cum = np.concatenate([[0.0], np.cumsum(seg)])
            total = cum[-1] or 1.0
            # découpe en pas de 0,5° au plus : une corde plus longue passerait sous la surface
            n = np.where(keep, np.maximum(1, np.ceil(seg / 0.5)).astype(int), 0)
            if not n.sum():
                continue
            i = np.repeat(np.arange(len(seg)), n)
            m = np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)
            t0, t1 = m / n[i], (m + 1) / n[i]
            for t in (t0, t1):
                lon, lat = a[i, 0] + (c[i, 0] - a[i, 0]) * t, a[i, 1] + (c[i, 1] - a[i, 1]) * t
                la, lo = lat * DEG, lon * DEG
                rows.append(np.stack([np.cos(la) * np.cos(lo) * 1.0015, np.sin(la) * 1.0015,
                                      -np.cos(la) * np.sin(lo) * 1.0015, (cum[i] + seg[i] * t) / total], 1))
        if not rows:
            return None
        starts = np.concatenate([r[:, :3] for r in rows[0::2]])
        self.border_pts = starts[:: max(1, len(starts) // 3000)].copy()
        # rows alterne (début, fin) par anneau : on entrelace pour obtenir des paires de sommets
        pairs = [np.stack([rows[j], rows[j + 1]], 1).reshape(-1, 4) for j in range(0, len(rows), 2)]
        buf = self.ctx.buffer(np.concatenate(pairs).astype("f4"))
        return self.ctx.vertex_array(self.p_border, [(buf, "3f 1f", "in_pos", "in_s")]), buf

    def _draw_border(self, P, V, model, sun):
        tour = self.tour
        stop = tour.cur if tour else None
        cc = stop.key if stop is not None and stop.flag == stop.key else None
        if cc is None or tour.alpha <= 0.01:
            return
        if self.border[0] != cc:
            if self.border[1]:
                for res in self.border[1]:
                    res.release()
            self.border_pts = None
            self.border = (cc, self._border_vao(cc))
        if not self.border[1]:
            return
        ctx = self.ctx
        ctx.enable(moderngl.BLEND | moderngl.DEPTH_TEST)
        ctx.disable(moderngl.CULL_FACE)
        ctx.blend_func = moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
        ctx.screen.depth_mask = False
        pb = self.p_border
        pb["uProj"].write(P)
        pb["uView"].write(V)
        pb["uModel"].write(gl(model))
        pb["uSun"].value = tuple(sun)
        pb["uViewport"].value = (float(self.w), float(self.h))
        pb["uColor"].value = BORDER_COLOR
        pb["uReveal"].value = _smooth(tour.dwell / BORDER_DRAW) * 1.0001
        k = self.h / 1080
        for width, soft, alpha in ((6.0 * k, 1.0, 0.16), (1.8 * k, 0.0, 0.9)):   # halo, puis trait
            pb["uWidth"].value = width
            pb["uSoft"].value = soft
            pb["uAlpha"].value = alpha * tour.alpha
            self.border[1][0].render(moderngl.LINES)

    # --- visite : avions et satellites ----------------------------------
    def _vehicle(self, now, kind=None):
        """Étape « véhicule » de la visite : un avion ou un satellite au hasard, ou None."""
        if kind in ("iss", "tiangong", "hubble"):
            norad = {"iss": 25544, "tiangong": 48274, "hubble": 20580}[kind]
            return self._sat_stop(now, norad=norad) if self.catalog else None
        ok = {"avion": self.plane_cpu is not None, "satellite": bool(self.catalog),
              "telescope": bool(self.catalog and self.catalog.counts.get("telescope")), "lune": True}
        kinds = [k for k in TOUR_PICK if ok[k] and kind in (None, k)]
        # tirage pondéré sans remise : sans avion récent (source en panne), un satellite
        kinds.sort(key=lambda k: random.random() ** (1 / TOUR_PICK[k]), reverse=True)
        for k in kinds:
            stop = (self._plane_stop(now) if k == "avion" else self._moon_stop(now) if k == "lune" else
                    self._sat_stop(now, cat="telescope") if k == "telescope" else self._sat_stop(now))
            if stop:
                return stop
        return None

    def _plane_country(self, hexa):
        if self.icao is None:
            try:
                self.icao = json.loads(ICAO_FILE.read_text())
            except (OSError, ValueError):
                self.icao = []
        try:
            a = int(hexa, 16)
        except ValueError:
            return None
        return next((cc for lo, hi, cc in self.icao if lo <= a <= hi), None)

    def _plane_stop(self, now):
        p, u, rows, ids = self.plane_cpu
        age = now - rows[:, 5]
        ok = np.flatnonzero((age < 900) & (rows[:, 4] > 80) & (rows[:, 2] > 3000)
                            & np.array([bool(i[1]) for i in ids]))
        if not len(ok):
            return None
        i = int(random.choice(ok))
        p0, u0 = p[i].copy(), u[i].copy()
        _lat, _lon, alt, track, speed, t0 = rows[i]
        hexa, callsign, actype = (list(ids[i]) + ["", "", ""])[:3]

        def pos(now, rot, p0=p0, u0=u0, alt=alt, speed=speed, t0=t0):
            th = speed * (now - t0) / 6371000.0
            return rot @ ((p0 * math.cos(th) + u0 * math.sin(th)) * (1.003 + alt / 6371000.0))

        cc = self._plane_country(hexa) if hexa else None
        sub = ["AVION"] + ([self.tour.country[cc].upper()] if cc in self.tour.country else []) \
            + ([actype] if actype else [])
        detail = f"altitude {alt:,.0f} m · {speed * 3.6:,.0f} km/h · cap {track:.0f}°".replace(",", " ")
        return Stop(f"avion {hexa}", pos, callsign or hexa.upper(), " · ".join(sub), detail,
                    flag=cc, h=1.1)

    @staticmethod
    def _moon_stop(now):
        """Étape « Lune » : face visible quand elle est surtout éclairée vue de la Terre ;
        sinon vue de derrière, face cachée au soleil et Terre au-dessus de son bord."""
        k, waxing, age = moon_phase(now)
        far = k < 0.5

        def view(now):
            m = moon_position(now)
            u = m / np.linalg.norm(m)
            south = u[1] * u - np.array([0.0, 1.0, 0.0])
            south /= np.linalg.norm(south)
            if not far:
                return m - u * 2.3 + south * 0.3, m
            eye = m + u * 3.2 - south * 0.5                  # au-dessus de la ligne Terre-Lune : la Terre en haut
            look = (m - eye) / np.linalg.norm(m - eye) + -eye / np.linalg.norm(eye)
            return eye, eye + look / np.linalg.norm(look) * 3.2

        if k < 0.03:
            name = "NOUVELLE LUNE"
        elif k > 0.97:
            name = "PLEINE LUNE"
        elif abs(k - 0.5) < 0.06:
            name = "PREMIER QUARTIER" if waxing else "DERNIER QUARTIER"
        elif k < 0.5:
            name = "PREMIER CROISSANT" if waxing else "DERNIER CROISSANT"
        else:
            name = "GIBBEUSE CROISSANTE" if waxing else "GIBBEUSE DÉCROISSANTE"
        m, sun = moon_position(now), sun_direction(now).astype("f8")
        along = m @ sun
        axis = np.linalg.norm(m - along * sun)         # distance à l'axe de l'ombre de la Terre
        if along < 0 and axis < 1.02 + along * 0.00465 - MOON_RADIUS:
            name = "ÉCLIPSE TOTALE"
        elif along < 0 and axis < 1.02 + along * 0.00465 + MOON_RADIUS:
            name = "ÉCLIPSE PARTIELLE"
        elif along < 0 and axis < 1.02 - along * 0.00465 + MOON_RADIUS:
            name = "ÉCLIPSE PAR LA PÉNOMBRE"
        km = (np.linalg.norm(m) - 1 - MOON_RADIUS) * R_EARTH
        detail = (f"éclairée à {k * 100:.0f} % · {km:,.0f} km de la surface · âge {age:.1f} j"
                  .replace(",", " ").replace(".", ","))
        if far:
            detail += " · face cachée"
        return Stop("lune", lambda now, rot: moon_position(now), "La Lune",
                    "SATELLITE NATUREL · " + name, detail, dot=(0.82, 0.80, 0.74),
                    view=view, radius=MOON_RADIUS)

    def _sat_stop(self, now, norad=None, cat=None):
        c = self.catalog
        forced = cat
        for _ in range(20):
            cat = forced or random.choices(list(SAT_PICK), weights=list(SAT_PICK.values()))[0]
            pool = [i for i, k in enumerate(c.cats) if k == cat] if c.counts.get(cat) else []
            if norad is not None:            # satellite demandé (--capital iss)
                pool = [i for i, n in enumerate(c.norads) if n == norad]
                cat = c.cats[pool[0]] if pool else cat
            if not pool:
                continue
            if cat == "telescope":           # une mission = une chance (les 4 satellites PUNCH comptent pour un)
                mission = random.choice(sorted({TELESCOPES[c.norads[j]][0].split()[0] for j in pool}))
                pool = [j for j in pool if TELESCOPES[c.norads[j]][0].split()[0] == mission]
            i = random.choice(pool)
            st = Catalog.state(c.sats[i], now)
            if st is None:
                continue
            p, v = st
            r = float(np.linalg.norm(p))
            sat = c.sats[i]

            def pos(now, rot, sat=sat, last=[p]):
                s = Catalog.state(sat, now)
                if s is not None:
                    last[0] = s[0]
                return last[0]

            low = r < 1.6                    # orbite basse : caméra plus proche, la Terre en fond
            orbit = f"altitude {(r - 1) * R_EARTH:,.0f} km · {v:.2f} km/s".replace(",", " ").replace(".", ",")
            tel = TELESCOPES.get(c.norads[i])
            if tel:
                name, domain, agency = tel
                title, sub, detail = name, "TÉLESCOPE SPATIAL · " + domain.upper(), f"{agency} · {orbit}"
            else:
                title = c.names[i] or f"NORAD {c.norads[i]}"
                sub, detail = "SATELLITE · " + SAT_KIND[cat].upper(), f"{orbit} · NORAD {c.norads[i]}"
            return Stop(f"sat {c.norads[i]}", pos, title, sub, detail,
                        dot=tuple(c.colors[i]), h=0.85 if low else 0.35 * r)
        return None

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
        elif self.tour:
            fov = 30
            eye, target = self.tour.camera(time.monotonic(), now, rot_y(gmst(now))[:3, :3].astype("f8"))
            view = look_at(eye, target, np.array([0, 1, 0.0]))
            offset = 0.28
        else:
            fov = 30
            az = sun_az + 1.05 + 0.35 * math.sin(now / 900)
            el = 0.12 + 0.28 * math.sin(now / 1300)
            eye = np.array([math.cos(az) * math.cos(el), math.sin(el), math.sin(az) * math.cos(el)]) * 5.4
            view = look_at(eye, np.zeros(3), np.array([0, 1, 0.0]))
            offset = 0.28        # Terre décalée vers la droite (icônes à gauche)
        proj = perspective(fov, aspect, max(0.01, 0.002 * float(np.linalg.norm(eye))), 2000)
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
                 for k in ("starlink", "leo", "meo", "geo", "heo", "telescope") if c.counts.get(k)]
        if self.quakes:
            items.append((QUAKE_COLOR, f"séismes 7 j {len(self.quakes)}"))
        if self.plane_count:
            items.append((PLANE_COLOR, f"avions {self.plane_count:,}".replace(",", " ")))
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
        # ombre douce : la légende reste lisible quand la Terre passe dessous (visite des capitales)
        shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        shadow.putalpha(img.getchannel("A").point(lambda v: min(255, v * 2)))
        ImageDraw.Draw(shadow).rounded_rectangle((6, 4, W - 3, 42), radius=10, fill=(0, 0, 0, 80))
        shadow = shadow.filter(ImageFilter.GaussianBlur(4))
        img = Image.alpha_composite(shadow, img)
        if self.hud_tex:
            self.hud_tex[0].release()
        self.hud_tex = self._upload_rgba(img)

    def _caption(self, stop):
        """Drapeau (ou pastille), titre, sous-titre et détail, avec une ombre douce pour rester lisible de jour."""
        k = self.h / 1080
        f_cap = ImageFont.truetype(FONT_REG, round(32 * k))
        f_cty = ImageFont.truetype(FONT, round(18 * k))
        f_pos = ImageFont.truetype(FONT, round(13 * k))
        flag_h = round(34 * k)
        flag = Image.new("RGBA", (0, flag_h))
        if stop.flag:
            try:
                flag = Image.open(FLAGS / f"{stop.flag}.png").convert("RGBA")
                flag = flag.resize((max(1, round(flag.width * flag_h / flag.height)), flag_h), Image.LANCZOS)
            except OSError:
                pass
        elif stop.dot:                       # satellite : pastille de la couleur de sa catégorie
            n = flag_h * 4
            big = Image.new("RGBA", (n, n), (0, 0, 0, 0))
            rgb = to_srgb(stop.dot)
            ImageDraw.Draw(big).ellipse((n * 0.3, n * 0.3, n * 0.7, n * 0.7), fill=(*rgb, 255))
            glow = big.filter(ImageFilter.GaussianBlur(n * 0.08))
            flag = Image.alpha_composite(glow, big).resize((flag_h, flag_h), Image.LANCZOS)
        lines = [(stop.title, f_cap, (245, 248, 255, 245)),
                 (stop.subtitle, f_cty, (205, 220, 245, 215)),
                 (stop.detail, f_pos, (190, 205, 235, 150))]
        gap, pad = round(16 * k), round(14 * k)
        tx = (flag.width + gap) if flag.width else 0
        heights = [round(40 * k), round(26 * k), round(18 * k)]
        W = pad * 2 + tx + max(int(f.getlength(t)) + (len(t) * 2 if f is f_cty else 0) for t, f, _ in lines) + 4
        H = pad * 2 + max(flag_h, sum(heights))
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dr, ds = ImageDraw.Draw(img), ImageDraw.Draw(shadow)
        y0 = pad + (H - 2 * pad - sum(heights)) // 2
        if flag.width:
            fy = pad + (H - 2 * pad - flag_h) // 2
            img.paste(flag, (pad, fy), flag)
            if stop.flag:                    # drapeau : liseré clair et ombre ; la pastille n'en a pas
                ds.rectangle((pad - 2, fy - 2, pad + flag.width + 2, fy + flag_h + 2), fill=(0, 0, 0, 200))
                dr.rectangle((pad - 1, fy - 1, pad + flag.width, fy + flag_h), outline=(255, 255, 255, 70))
        y = y0
        for (text, font, color), h in zip(lines, heights):
            x = pad + tx
            spacing = 2 if font is f_cty else 0
            for ch in text:
                ds.text((x, y), ch, font=font, fill=(0, 0, 0, 230))
                dr.text((x, y), ch, font=font, fill=color)
                x += font.getlength(ch) + spacing
            y += h
        # voile sombre aux bords fondus : lisible même au-dessus des nuages en plein jour
        veil = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(veil).rounded_rectangle((pad // 2, pad // 2, W - pad // 2, H - pad // 2),
                                               radius=pad, fill=(0, 0, 0, 105))
        shadow = Image.alpha_composite(veil, shadow).filter(ImageFilter.GaussianBlur(round(6 * k)))
        return self._upload_rgba(Image.alpha_composite(shadow, img))

    def _marker(self):
        """Repère de la capitale : un anneau fin et un point, dessinés en 4× puis réduits."""
        k = self.h / 1080
        n = round(30 * k)
        big = Image.new("RGBA", (n * 4, n * 4), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        c, r = n * 2, n * 2 - 10
        d.ellipse((c - r, c - r, c + r, c + r), outline=(0, 0, 0, 150), width=round(14 * k))  # liseré sombre
        d.ellipse((c - r, c - r, c + r, c + r), outline=(255, 236, 200, 235), width=round(6 * k))
        d.ellipse((c - 13 * k, c - 13 * k, c + 13 * k, c + 13 * k), fill=(0, 0, 0, 150))
        d.ellipse((c - 9 * k, c - 9 * k, c + 9 * k, c + 9 * k), fill=(255, 245, 225, 255))
        return self._upload_rgba(big.resize((n, n), Image.LANCZOS))

    def _draw_quad(self, tex_size, x_px, y_px, alpha=1.0):
        """Dessine une texture à la position (x_px, y_px) = coin haut-gauche, en pixels."""
        tex, (tw, th) = tex_size
        tex.use(0)
        self.p_quad["uAlpha"].value = alpha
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
        # de près (visite des capitales), les points ne grossissent pas autant que la distance le voudrait
        near_k = min(1.0, float(np.linalg.norm(eye)) / TOUR_FAR) ** 0.85 if self.tour else 1.0
        # vue lointaine (trajet vers la Lune) : satellites et avions s'estompent, la Terre reste lisible
        far_fade = min(1.0, max(0.1, 1 - (float(np.linalg.norm(eye)) - 12) / 20))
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
        moon_m, moon_p = moon_model(now)
        pe["uMoon"].value = tuple(moon_p)
        self.tex_day.use(0)
        self.tex_night.use(1)
        self.tex_brc.use(2)
        if self.tex_clouds:
            self.tex_clouds.use(3)
        self.earth.render()

        # Lune (position, phase et éclipses réelles)
        pm = self.p_moon
        pm["uProj"].write(P)
        pm["uView"].write(V)
        pm["uModel"].write(gl(moon_m))
        pm["uSun"].value = tuple(sun)
        pm["uCam"].value = tuple(eye)
        self.tex_moon.use(0)
        self.tex_moon_n.use(1)
        self.moon.render()

        # contour du pays visité (sous l'atmosphère, qui le voile près du bord)
        if self.tour:
            self._draw_border(P, V, rot_y(gmst(now)), sun)
            ctx.enable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)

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

        # aurores (volume au-dessus des pôles, tourne avec la Terre), calculées à demi-résolution
        # dans une image à part puis ajoutées à l'écran : le volume coûte cher, sa lueur est douce
        model = rot_y(gmst(now))
        if self.tex_aurora:
            aw, ah = max(1, self.w // 2), max(1, self.h // 2)
            if self.aur_fbo is None or self.aur_fbo.size != (aw, ah):
                if self.aur_fbo:
                    self.aur_fbo.release()
                    self.aur_tex.release()
                self.aur_tex = ctx.texture((aw, ah), 4)
                self.aur_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
                self.aur_fbo = ctx.framebuffer(color_attachments=[self.aur_tex])
            self.aur_fbo.use()
            self.aur_fbo.clear(0, 0, 0, 0)
            ctx.disable(moderngl.DEPTH_TEST)     # la Terre est prise en compte dans le calcul du rayon
            ctx.cull_face = "back"
            pr = self.p_aurora
            pr["uProj"].write(P)
            pr["uView"].write(V)
            pr["uModel"].write(gl(model))
            pr["uSun"].value = tuple(sun)
            pr["uCam"].value = tuple(eye)
            pr["uTime"].value = now % 86400.0
            pr["uTop"].value = AURORA_TOP
            pr["uBottom"].value = AURORA_BOTTOM
            pr["uGain"].value = AURORA_GAIN
            self.tex_aurora.use(4)
            self.aurora.render()
            ctx.screen.use()
            ctx.viewport = (0, 0, self.w, self.h)
            ctx.disable(moderngl.CULL_FACE)
            self.aur_tex.use(0)
            self.p_quad["uRect"] = (-1.0, 1.0, 2.0, -2.0)   # image OpenGL : pas de retournement
            self.p_quad["uAlpha"].value = 1.0
            self.quad.render(moderngl.TRIANGLE_STRIP)
            ctx.enable(moderngl.DEPTH_TEST)
        ctx.disable(moderngl.CULL_FACE)

        # séismes (posés sur la surface, tournent avec la Terre)
        if self.quake_vao:
            pq = self.p_quake
            pq["uProj"].write(P)
            pq["uView"].write(V)
            pq["uModel"].write(gl(model))
            pq["uNow"].value = now - self.quake_ref
            self.quake_vao.render(moderngl.TRIANGLE_STRIP, instances=len(self.quakes))

        # avions (estime le long de leur cap entre deux instantanés)
        if self.plane_vaos:
            pp = self.p_plane
            pp["uProj"].write(P)
            pp["uView"].write(V)
            pp["uModel"].write(gl(model))
            pp["uNow"].value = now - self.plane_ref
            pp["uScale"].value = self.h / 1080 * near_k
            pp["uTrail"].value = PLANE_TRAIL
            (heads, _), (trails, _) = self.plane_vaos
            pp["uPoint"].value = 0.0
            pp["uColor"].value = tuple(c * 0.22 * far_fade for c in PLANE_COLOR)
            trails.render(moderngl.LINES)
            pp["uPoint"].value = 1.0
            pp["uColor"].value = tuple(c * PLANE_GAIN * far_fade for c in PLANE_COLOR)
            heads.render(moderngl.POINTS)

        # satellites
        state = self.update_frames(now)
        station_pos = {}
        if state:
            vao, u, ia, ib = state
            ps = self.p_sat
            ps["uProj"].write(P)
            ps["uView"].write(V)
            ps["uT"].value = u
            ps["uScale"].value = self.h / 1080 * near_k
            ps["uFade"].value = far_fade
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
            followed = None                  # station suivie par la visite : sa légende remplace l'étiquette
            if self.tour and self.tour.alpha > 0.01 and self.tour.cur.key.startswith("sat "):
                followed = LABELLED.get(int(self.tour.cur.key[4:]))
            far = float(np.linalg.norm(eye)) > 12
            for name, p in station_pos.items():
                if not far and name in self.labels and name != followed and not self._occluded(p, eye):
                    clip = proj @ view @ np.append(p, 1.0)
                    if clip[3] > 0:
                        sx = (clip[0] / clip[3] + 1) / 2 * self.w
                        sy = (1 - clip[1] / clip[3]) / 2 * self.h
                        lab = self.labels[name]
                        self._draw_quad(lab, sx + 8, sy - lab[1][1] / 2)
            if self.tour and self.tour.alpha > 0.01:
                stop = self.tour.cur
                if self.caption_cc is not stop:
                    if self.caption:
                        self.caption[0].release()
                    self.caption, self.caption_cc = self._caption(stop), stop
                    self.cap_x = None
                if self.marker is None:
                    self.marker = self._marker()
                p = self.tour.target
                clip = proj @ view @ np.append(p, 1.0)
                if clip[3] > 0:
                    sx = (clip[0] / clip[3] + 1) / 2 * self.w
                    sy = (1 - clip[1] / clip[3]) / 2 * self.h
                    a = self.tour.alpha
                    mw, mh = self.marker[1]
                    cw, ch = self.caption[1]
                    if stop.radius:              # astre : pas de repère, légende au-delà de son disque
                        rpx = stop.radius * proj[1, 1] / clip[3] * self.h / 2
                        x = self._caption_x(stop, sx, sy, cw, ch, (rpx + 20 * self.h / 1080) / 0.6,
                                           model, proj @ view, eye)
                    else:
                        self._draw_quad(self.marker, sx - mw / 2, sy - mh / 2, a)
                        x = self._caption_x(stop, sx, sy, cw, ch, mw, model, proj @ view, eye)
                    if self.cap_x is None:
                        self.cap_x = x
                    self.cap_x += (x - self.cap_x) * 0.25                # sans à-coups
                    self._draw_quad(self.caption, self.cap_x, sy - ch / 2, a)
            for lab, c, _t in ([] if far else self.quake_labels):
                p = model[:3, :3] @ c
                to_eye = eye - p
                if p @ to_eye < 0.35 * np.linalg.norm(to_eye):   # face cachée ou trop près du bord
                    continue
                clip = proj @ view @ np.append(p, 1.0)
                sx = (clip[0] / clip[3] + 1) / 2 * self.w
                sy = (1 - clip[1] / clip[3]) / 2 * self.h
                self._draw_quad(lab, sx + 10, sy - lab[1][1] / 2)

    def _caption_x(self, stop, sx, sy, cw, ch, mw, model, pv, eye):
        """Abscisse de la légende : à droite du marqueur, mais au-delà du contour du pays
        sur la hauteur qu'elle occupe ; à gauche du contour si la place manque à droite."""
        right_x = sx + mw * 0.6
        left_x = sx - mw * 0.6 - cw
        pts = self.border_pts
        if pts is not None and self.border[0] == stop.key:
            w = pts @ model[:3, :3].T
            front = np.einsum("ij,ij->i", w, eye - w) > 0           # face visible de la Terre
            clip = np.c_[w, np.ones(len(w))] @ pv.T
            ok = front & (clip[:, 3] > 0)
            x = (clip[:, 0] / clip[:, 3] + 1) / 2 * self.w
            y = (1 - clip[:, 1] / clip[:, 3]) / 2 * self.h
            band = ok & (np.abs(y - sy) < ch / 2 + 8) & (np.abs(x - sx) < 0.45 * self.w)
            gap = 14 * self.h / 1080
            right, left = x[band & (x > sx)], x[band & (x < sx)]
            if right.size:
                right_x = max(right_x, float(right.max()) + gap)
            if left.size:
                left_x = min(left_x, float(left.min()) - gap - cw)
        if right_x + cw <= self.w - 24:
            return right_x
        return left_x if left_x >= 24 else sx + mw * 0.6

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
    ap.add_argument("--shot-after", type=float, default=4.0, help="délai avant la capture (s)")
    ap.add_argument("--stats", action="store_true", help="affiche la cadence réelle toutes les 10 s")
    ap.add_argument("--no-tour", action="store_true", help="vue principale : globe fixe, sans visite des capitales")
    ap.add_argument("--capital", help="vue principale : première étape de la visite "
                                      "(code pays, ex. fr, ou « avion », « satellite », « telescope », « iss », « tiangong », « hubble », « lune »)")
    ap.add_argument("--at", help="date simulée, ex. 2026-08-12T17:45Z (tests)")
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
        (PLANE_FILE, lambda: scene.set_planes(*load_planes(PLANE_FILE))),
    ]
    next_tle_check = 0.0
    start_real = time.time()
    sim0 = start_real
    if args.at:
        from datetime import datetime
        sim0 = datetime.fromisoformat(args.at.replace("Z", "+00:00")).timestamp()
    start_mono = time.monotonic()
    frame_dt = 1.0 / args.fps
    shot_at = time.monotonic() + args.shot_after if args.screenshot else None
    stats_frames, stats_t, stats_busy = 0, time.monotonic(), 0.0

    while not glfw.window_should_close(win):
        t_frame = time.monotonic()
        glfw.poll_events()
        now = sim0 + (time.time() - start_real) * args.speed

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
        fast = scene.tour is not None and scene.tour.flying
        delay = (min(frame_dt, 1.0 / TOUR_FPS) if fast else frame_dt) - busy
        if delay > 0:
            time.sleep(delay)
    glfw.terminate()


if __name__ == "__main__":
    os.nice(5)
    main()
