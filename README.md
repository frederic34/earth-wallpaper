# Earth Wallpaper

Fond d'écran animé pour GNOME (X11) : la Terre en 3D avec ses ~16 000 satellites
actifs, à leur position réelle, calculée en continu.

![Vue principale : la Terre, les satellites, les séismes de la semaine et la légende](docs/hero.jpg)

- **Terre** : jour/nuit au vrai terminateur (position du Soleil calculée), lumières
  des villes côté nuit, reflet du Soleil sur les océans, nuages, halo atmosphérique.
  La rotation suit le temps sidéral réel.
- **Satellites** : orbites CelesTrak propagées avec SGP4 toutes les 2 s, puis
  interpolées à chaque image. Ceux qui passent dans l'ombre de la Terre s'assombrissent.
  Couleurs : Starlink (bleu), autres orbites basses (blanc/vert d'eau),
  GNSS et orbites moyennes (ambre), géostationnaires (rose), elliptiques (violet).
  L'ISS et Tiangong ont une trace dorée et leur nom.
- **Séismes** : ceux de magnitude 2,5 ou plus des 7 derniers jours (USGS, repli EMSC),
  rafraîchis toutes les 10 min. Un point orangé dont la taille suit la magnitude ;
  pendant 24 h, des ondes s'en échappent, plus vives les premières heures, puis le
  point pâlit jusqu'à disparaître au bout d'une semaine. Sur l'écran principal, les
  séismes de magnitude 5,5 ou plus des dernières 48 h sont nommés (un par zone).
- **Aurores** : prévision OVATION de la NOAA (probabilité d'aurore sur tout le globe,
  à 30–90 min), rafraîchie toutes les 10 min. Deux couches lumineuses au-dessus des
  ovales polaires, verte vers 110 km et rouge plus haut, avec des rideaux qui
  ondulent ; elles brillent côté nuit et presque pas côté jour. La légende donne
  l'indice Kp.
- **Nuages réels** : carte mondiale du jour, assemblée à partir des satellites
  géostationnaires (projet *live-cloud-maps*, mise à jour toutes les 3 h environ),
  vérifiée toutes les heures. Sans réseau, la texture de nuages fixe reprend le relais.
- **Une vue par écran** :
  - écran principal : `hero`, la Terre décalée à droite, avec l'heure UTC et la légende ;
  - écrans secondaires : `wide`, vue lointaine avec l'anneau géostationnaire, puis
    `limb`, survol en orbite basse face à l'horizon.

| `wide` | `limb` |
|---|---|
| ![Vue lointaine avec l'anneau des satellites géostationnaires](docs/wide.jpg) | ![Survol en orbite basse, côté nuit, face à l'horizon](docs/limb.jpg) |

## Installation

```bash
./install.sh
```

Le script crée l'environnement Python `.venv`, installe l'extension GNOME
`earth-wallpaper@screen-background` et ajoute le démarrage automatique
(`~/.config/autostart/earth-wallpaper.desktop`).

**Une seule fois après l'installation**, recharge GNOME Shell pour qu'il découvre
l'extension : `Alt+F2`, tape `r`, puis Entrée (en session X11), ou ferme et rouvre
ta session. Tant que l'extension n'est pas chargée, l'animation s'affiche
*par-dessus* les icônes du bureau, mais les clics passent quand même au travers.

## Utilisation

```bash
.venv/bin/python earth_wallpaper.py &        # démarrer
.venv/bin/python earth_wallpaper.py --stop   # arrêter
.venv/bin/python earth_wallpaper.py --fps 30 # plus fluide (défaut : 10)
.venv/bin/python earth_wallpaper.py --gpu nvidia # rendu sur la carte NVIDIA
```

Pour tester une vue dans une fenêtre normale :

```bash
.venv/bin/python renderer.py --windowed --view hero    # ou wide, limb
.venv/bin/python renderer.py --windowed --speed 60     # temps accéléré ×60
.venv/bin/python renderer.py --windowed --stats        # cadence réelle
```

Pour désactiver le démarrage automatique, supprime
`~/.config/autostart/earth-wallpaper.desktop`.

## Fonctionnement

| Fichier | Rôle |
|---|---|
| `earth_wallpaper.py` | Superviseur : un moteur de rendu par écran, relance en cas d'arrêt, suivi des branchements d'écrans, pause pendant le verrouillage de session, mise à jour des TLE |
| `renderer.py` | Rendu OpenGL 3.3 (glfw + moderngl) d'une vue, SGP4 vectorisé (`sgp4.SatrecArray`) |
| `gnome-extension/` | Affiche la fenêtre de rendu dans le calque du fond d'écran de GNOME (un clone Clutter sous les icônes de Desktop Icons NG) et masque la fenêtre réelle |
| `data/quakes.json` | Séismes de la semaine (USGS `2.5_week`, ou EMSC si l'USGS ne répond pas) |
| `data/aurora.png`, `data/aurora.json` | Grille OVATION 360×181 (probabilité 0–100 %) et indice Kp |
| `data/clouds.jpg` | Carte des nuages 4096×2048 (`clouds.matteason.co.uk`) |
| `data/active.tle` | Cache des orbites (CelesTrak `GROUP=active`), rafraîchi au plus toutes les 12 h |
| `assets/textures/` | Textures de la Terre (jour, nuit, relief/rugosité/nuages), fournies avec les exemples three.js et dérivées des images NASA |

Les fenêtres de rendu sont de type `_NET_WM_WINDOW_TYPE_DESKTOP`, sans zone de clic
(forme d'entrée X vide). Les clics vont donc directement aux icônes et au menu du bureau.

### Consommation

Mesuré pour trois écrans en 1080p : environ 10 % d'un cœur de CPU à 10 images/s
(réglage par défaut), 15 % à 15 images/s et 30 % à 30 images/s. Le rendu se fait
sur le GPU Intel, ou sur la NVIDIA avec `--gpu nvidia` (PRIME render offload en mode
On-Demand ; en mode PRIME « nvidia » le rendu y est déjà natif et l'offload est désactivé,
car il rendait l'animation invisible). La charge
CPU est la même, et la NVIDIA est de toute façon active car elle pilote les écrans externes.
L'animation est suspendue (SIGSTOP) pendant que la session est verrouillée.

### Notes

- CelesTrak n'autorise qu'un téléchargement par groupe toutes les 2 h et renvoie
  `403` sinon. Si `GROUP=active` est refusé au premier lancement, le superviseur
  assemble une liste de repli à partir des groupes thématiques (Starlink, GNSS,
  géostationnaires…), qui est remplacée dès que possible.
- Le service d'événements sismiques d'IRIS (`service.iris.edu/fdsnws/event`) a été
  fermé ; l'USGS, qu'il relayait, est la source principale.
- Un premier prototype utilisait WebKitGTK et three.js. Il a été abandonné : sur
  cette machine (Intel UHD 630 + Quadro P600), le moteur DMA-BUF de WebKitGTK fige
  `requestAnimationFrame`, et le moteur de repli consommait plus de 300 % de CPU.

## Licence

Code sous licence [MIT](LICENSE).

Les textures de `assets/textures/` proviennent des exemples de
[three.js](https://github.com/mrdoob/three.js) (licence MIT) et sont dérivées
d'images de la NASA (domaine public). Les données téléchargées au lancement
restent soumises aux conditions de leurs fournisseurs : CelesTrak, USGS, EMSC,
NOAA SWPC et *live-cloud-maps*.
