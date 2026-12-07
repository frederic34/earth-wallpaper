# Earth Wallpaper

Fond d'écran animé pour GNOME (X11) : la Terre en 3D avec ses ~16 000 satellites
actifs, à leur position réelle, calculée en continu.

![Vue principale : arrêt au-dessus de Brasilia pendant la visite des capitales](docs/hero.jpg)

- **Terre** : jour/nuit au vrai terminateur (position du Soleil calculée), lumières
  des villes côté nuit, reflet du Soleil sur les océans, nuages, halo atmosphérique.
  La rotation suit le temps sidéral réel.
- **Satellites** : orbites CelesTrak propagées avec SGP4 toutes les 2 s, puis
  interpolées à chaque image. Ceux qui passent dans l'ombre de la Terre s'assombrissent.
  Couleurs : Starlink (bleu), autres orbites basses (blanc/vert d'eau),
  GNSS et orbites moyennes (ambre), géostationnaires (rose), elliptiques (violet),
  télescopes spatiaux (vert tendre). L'ISS et Tiangong ont une trace dorée et leur nom,
  Hubble une trace verte et le sien.
- **Lune** : à sa position réelle (distance comprise), avec sa phase, la lumière
  cendrée sur sa partie sombre et le relief de la sonde LRO. Les éclipses sont
  calculées : la Lune rougit dans l'ombre de la Terre, et l'ombre de la Lune passe
  sur la Terre pendant une éclipse de Soleil. Vue depuis la Terre, elle ne fait que
  0,5° : on la croise surtout pendant la visite (ci-dessous).
- **Séismes** : ceux de magnitude 2,5 ou plus des 7 derniers jours (USGS, repli EMSC),
  rafraîchis toutes les 10 min. Un point orangé dont la taille suit la magnitude ;
  pendant 24 h, des ondes s'en échappent, plus vives les premières heures, puis le
  point pâlit jusqu'à disparaître au bout d'une semaine. Sur l'écran principal, les
  séismes de magnitude 5,5 ou plus des dernières 48 h sont nommés (un par zone).
- **Aurores** : prévision OVATION de la NOAA (probabilité d'aurore sur tout le globe,
  à 30–90 min), rafraîchie toutes les 10 min. Elles sont calculées en volume, entre
  90 et 330 km d'altitude : des rideaux fins allongés le long de l'ovale, qui
  s'allument et s'éteignent par endroits, parcourus de rayons verticaux. Le bord
  inférieur est net vers 100 km, le vert domine jusqu'à 200 km, avec un rouge diffus
  au-dessus et une frange rose à la base pendant les fortes activités. Vues d'en
  haut, ce sont des arcs ; vues de biais, des draperies. Elles brillent côté nuit
  et presque pas côté jour. La légende donne l'indice Kp.
- **Nuages réels** : carte mondiale du jour, assemblée à partir des satellites
  géostationnaires (projet *live-cloud-maps*, mise à jour toutes les 3 h environ),
  vérifiée toutes les heures. Une carte incomplète (satellite manquant à la source,
  zone comblée par des traînées horizontales) est refusée : la précédente reste.
  Sans réseau, la texture de nuages fixe reprend le relais.
- **Avions** : les avions en vol (5 000 à 15 000 selon l'heure), en points crème
  avec une traînée de 10 min qui montre leur cap. Instantané toutes les 15 min ;
  entre deux, chaque avion avance sur son grand cercle à sa vitesse mesurée. Les
  données viennent de récepteurs ADS-B au sol tenus par des bénévoles : l'Europe et
  l'Amérique du Nord sont très denses, les océans et l'Afrique presque vides.
  Sources, dans l'ordre :
  1. [OpenSky Network](https://opensky-network.org) pour le globe entier
     (sans compte : environ 100 requêtes par jour, soit une toutes les 15 min) ;
  2. si OpenSky ne répond pas : [adsb.lol](https://adsb.lol), interrogé sur 62 zones
     de 463 km de rayon couvrant l'Europe et l'Amérique du Nord (une requête par
     seconde, environ 70 s) ;
  3. puis [adsb.fi](https://adsb.fi), sur les mêmes zones ;
  4. si tout est indisponible, le dernier instantané est conservé : les avions
     continuent sur leur lancée puis s'effacent au bout d'une heure.
- **Visite des capitales** (écran principal) : la caméra vole d'une capitale à
  l'autre, dans un ordre aléatoire qui passe par 194 pays (membres de l'ONU,
  Vatican et Palestine, sauf la Russie) avant de recommencer. Elle reste 24 s au-dessus de chacune,
  avec le drapeau, le nom de la capitale, le pays et les coordonnées. Le contour du
  pays se dessine en or pâle à l'arrivée (frontières Natural Earth, point de vue de la
  France pour les territoires disputés), puis la caméra repart :
  4 à 8,5 s de trajet, en reculant jusqu'à voir la Terre entière quand le saut est
  long. Pendant les trajets, la cadence monte à 30 images/s pour rester fluide.
  Une étape sur quatre environ, la caméra va plutôt suivre un avion, un satellite
  ou un télescope spatial tiré au hasard :
  - un avion : son indicatif, le drapeau du pays d'immatriculation (déduit de son
    adresse radio OACI), le type d'appareil quand la source le donne, puis son
    altitude, sa vitesse et son cap ;
  - un satellite : son nom, sa catégorie (Starlink, orbite basse, GNSS, géostationnaire,
    elliptique, station spatiale), puis son altitude, sa vitesse et son numéro NORAD.
    La caméra l'accompagne sur son orbite, et la Terre défile en dessous ;
  - un télescope spatial (une étape « véhicule » sur cinq) : Hubble, Chandra, Fermi,
    NuSTAR, XRISM, Einstein Probe, SVOM, SPHEREx, PUNCH… avec ce qu'il observe,
    son agence, son année de lancement, son altitude et sa vitesse. James Webb et
    Euclid n'y sont pas : ils tournent autour du point L2, à 1,5 million de km ;
  - la Lune (une étape « véhicule » sur dix environ) : 11 s de trajet, en reculant
    jusqu'à voir la Terre et la Lune ensemble. Quand elle est surtout éclairée vue
    de la Terre, la caméra regarde sa face visible ; sinon elle passe derrière, et
    montre la face cachée au soleil avec la Terre au-dessus du bord lunaire. La légende
    donne la phase (ou l'éclipse en cours), la part éclairée, la distance et l'âge
    de la Lune.

  | Kyiv, de nuit, sous les aurores | La Station spatiale internationale |
  |---|---|
  | ![Arrêt sur Kyiv de nuit : drapeau ukrainien, lumières de l'Europe et aurores au nord](docs/kyiv.jpg) | ![Arrêt sur la Station spatiale internationale, avec sa trace dorée, au-dessus des nuages](docs/iss.jpg) |

- **Une vue par écran** :
  - écran principal : `hero`, la visite des capitales (ou, avec `--no-tour`, la Terre
    entière décalée à droite), avec l'heure UTC et la légende ;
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
.venv/bin/python earth_wallpaper.py --no-tour    # écran principal sans la visite des capitales
```

Pour tester une vue dans une fenêtre normale :

```bash
.venv/bin/python renderer.py --windowed --view hero    # ou wide, limb
.venv/bin/python renderer.py --windowed --speed 60     # temps accéléré ×60
.venv/bin/python renderer.py --windowed --stats        # cadence réelle
.venv/bin/python renderer.py --windowed --capital jp   # commencer la visite par Tokyo
.venv/bin/python renderer.py --windowed --capital avion  # ou « satellite », « telescope », « iss », « hubble », « lune »
.venv/bin/python renderer.py --windowed --capital lune --at 2026-03-03T11:33Z  # date simulée : éclipse de Lune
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
| `data/planes.json` | Avions en vol : latitude, longitude, altitude, cap, vitesse, heure de la position ; adresse OACI, indicatif, type |
| `assets/capitals.json`, `assets/flags/` | Les 195 pays (nom français, capitale, coordonnées) et leurs drapeaux, fournis avec le dépôt ; `"tour": false` exclut un pays de la visite (la Russie) |
| `assets/icao_ranges.json` | Blocs d'adresses OACI par pays : le pays d'immatriculation d'un avion |
| `assets/borders.npz` | Contour de chacun de ces pays, simplifié à ~1 km près (560 Ko), régénéré par `tools/build_borders.py` |
| `tools/build_capitals.py` | Régénère ces trois fichiers (Wikidata, flagcdn.com, table OACI de tar1090) ; à relancer si une capitale change |
| `data/active.tle` | Cache des orbites (CelesTrak `GROUP=active`), rafraîchi au plus toutes les 12 h |
| `assets/textures/` | Textures de la Terre (jour, nuit, relief/rugosité/nuages), fournies avec les exemples three.js et dérivées des images NASA ; de la Lune (couleur LROC 2048×1024, relief LOLA converti en carte de normales) |

Les fenêtres de rendu sont de type `_NET_WM_WINDOW_TYPE_DESKTOP`, sans zone de clic
(forme d'entrée X vide). Les clics vont donc directement aux icônes et au menu du bureau.

### Consommation

Mesuré pour trois écrans en 1080p : environ 10 % d'un cœur de CPU à 10 images/s
(réglage par défaut), 15 % à 15 images/s et 30 % à 30 images/s. La visite des
capitales ajoute environ 3 % sur l'écran principal (6 % au lieu de 3 %), car ses
trajets passent à 30 images/s. Le rendu se fait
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

La liste des capitales vient de [Wikidata](https://www.wikidata.org) (CC0) ; les
drapeaux de `assets/flags/` viennent de [flagcdn.com](https://flagcdn.com), qui
reprend les images de Wikimedia Commons (domaine public pour l'essentiel). Les blocs
d'adresses OACI proviennent de l'annexe 10 de l'OACI, dans la version qu'en tient
[tar1090](https://github.com/wiedehopf/tar1090). Les contours des pays viennent de
[Natural Earth](https://www.naturalearthdata.com) (1:10m, domaine public).

Les textures de la Terre proviennent des exemples de
[three.js](https://github.com/mrdoob/three.js) (licence MIT) et sont dérivées
d'images de la NASA (domaine public). Celles de la Lune viennent du
[CGI Moon Kit](https://svs.gsfc.nasa.gov/4720) du NASA Scientific Visualization
Studio (images LRO/LROC et relief LOLA, domaine public). Les données téléchargées au lancement
restent soumises aux conditions de leurs fournisseurs : CelesTrak, USGS, EMSC,
NOAA SWPC, *live-cloud-maps*, OpenSky Network (usage non commercial),
adsb.lol (ODbL) et adsb.fi.
