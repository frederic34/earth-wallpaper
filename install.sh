#!/usr/bin/env bash
# Installe le fond d'écran animé Terre + satellites pour l'utilisateur courant.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
UUID="earth-wallpaper@screen-background"

echo "→ Environnement Python"
[ -d "$DIR/.venv" ] || python3 -m venv --system-site-packages "$DIR/.venv"
"$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt"

echo "→ Extension GNOME Shell (affichage sous les icônes du bureau)"
mkdir -p "$HOME/.local/share/gnome-shell/extensions"
ln -sfn "$DIR/gnome-extension/$UUID" "$HOME/.local/share/gnome-shell/extensions/$UUID"
current="$(gsettings get org.gnome.shell enabled-extensions)"
if [[ "$current" != *"$UUID"* ]]; then
  if [[ "$current" == "@as []" || "$current" == "[]" ]]; then
    gsettings set org.gnome.shell enabled-extensions "['$UUID']"
  else
    gsettings set org.gnome.shell enabled-extensions "${current%]}, '$UUID']"
  fi
fi
gnome-extensions enable "$UUID" 2>/dev/null || true

echo "→ Démarrage automatique à l'ouverture de session"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/earth-wallpaper.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Earth Wallpaper
Comment=Fond d'écran animé : la Terre et les satellites en temps réel
Exec=$DIR/.venv/bin/python $DIR/earth_wallpaper.py
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=5
NoDisplay=true
DESKTOP

echo
echo "Installé. Si l'extension vient d'être ajoutée, recharge GNOME Shell :"
echo "  Alt+F2, tape « r », Entrée (session X11), ou ferme puis rouvre ta session."
echo "Lancer maintenant :  $DIR/.venv/bin/python $DIR/earth_wallpaper.py &"
