// Place les fenêtres « earth-wallpaper-* » dans le calque du fond d'écran.
// La fenêtre réelle est rendue invisible (opacité 0) et un Clutter.Clone
// de son contenu est inséré au-dessus des fonds d'écran de GNOME, donc
// sous les icônes de Desktop Icons NG et sous toutes les fenêtres.
import Clutter from 'gi://Clutter';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const PREFIX = 'earth-wallpaper-';

export default class EarthWallpaperExtension extends Extension {
    enable() {
        this._tracked = new Map();   // MetaWindow -> {clone, actor, ids}
        this._group = Main.layoutManager._backgroundGroup;
        this._displayId = global.display.connect('window-created', (_d, win) => this._watch(win));
        // Garder les clones au-dessus des fonds d'écran recréés par GNOME
        this._childId = this._group.connect('child-added', () => this._raiseClones());
        for (const actor of global.get_window_actors())
            this._watch(actor.meta_window);
    }

    disable() {
        global.display.disconnect(this._displayId);
        this._group.disconnect(this._childId);
        for (const win of [...this._tracked.keys()])
            this._release(win);
        this._tracked = null;
        this._group = null;
    }

    _watch(win) {
        if (!win || this._tracked.has(win))
            return;
        if ((win.get_title() ?? '').startsWith(PREFIX)) {
            this._adopt(win);
        } else if (!win._earthTitleId) {
            win._earthTitleId = win.connect('notify::title', () => {
                if ((win.get_title() ?? '').startsWith(PREFIX)) {
                    win.disconnect(win._earthTitleId);
                    delete win._earthTitleId;
                    this._adopt(win);
                }
            });
        }
    }

    _adopt(win) {
        const actor = win.get_compositor_private();
        if (!actor) {
            // l'acteur n'existe pas encore : on réessaie au prochain cycle
            setTimeout(() => this._tracked && this._watch(win), 100);
            return;
        }
        const clone = new Clutter.Clone({source: actor, reactive: false});
        this._group.add_child(clone);
        const sync = () => {
            const rect = win.get_buffer_rect();
            clone.set_position(rect.x, rect.y);
            actor.opacity = 0;
        };
        const ids = [
            win.connect('position-changed', sync),
            win.connect('size-changed', sync),
            win.connect('unmanaged', () => this._release(win, false)),
        ];
        this._tracked.set(win, {clone, actor, ids});
        sync();
        this._raiseClones();
    }

    _release(win, restoreActor = true) {
        const entry = this._tracked?.get(win);
        if (!entry)
            return;
        for (const id of entry.ids)
            win.disconnect(id);
        entry.clone.destroy();
        if (restoreActor)
            entry.actor.opacity = 255;
        this._tracked.delete(win);
    }

    _raiseClones() {
        for (const {clone} of this._tracked.values())
            this._group.set_child_above_sibling(clone, null);
    }
}
