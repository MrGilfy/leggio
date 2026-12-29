# Installing Leggio

## Flathub

For most Linux distributions:

```sh
flatpak install flathub io.github.mrgilfy.leggio
```

The Flatpak can only see the files you give it: add your score folders in
Preferences, and open single PDFs from your file manager. Its settings and
library live in `~/.var/app/io.github.mrgilfy.leggio/`.

## Arch Linux

From the AUR, or `leggio-git` for the newest code:

```sh
yay -S leggio
```

## Flatpak bundle

If you can't use Flathub, each
[release](https://github.com/MrGilfy/leggio/releases/latest) has a
`leggio-<version>.flatpak` to install with `flatpak install --user`.

### From the bundle to Flathub

Flathub has the same app ID, so you can switch without losing your library.
Remove the bundle, keeping its data, then install from Flathub:

```sh
flatpak uninstall --user io.github.mrgilfy.leggio
flatpak install flathub io.github.mrgilfy.leggio
```

## From an older version

These steps are only for the Flatpak. Installs from the AUR or from source
keep their library as it is.

**From 0.4.0 or older:** Leggio shows a banner for each library folder it can
no longer open. Choose the folder again and its scores come back with their
annotations.

**From 0.3.0 or older:** the app ID was `io.github.MrGilfy.Leggio`. Before you
start the new version for the first time, move your library across and
uninstall the old ID:

```sh
mv ~/.var/app/io.github.MrGilfy.Leggio ~/.var/app/io.github.mrgilfy.leggio
flatpak uninstall io.github.MrGilfy.Leggio
```

## From source

Leggio needs Python 3.11 or newer, PyGObject, pycairo, GTK 4, libadwaita and
poppler-glib.

- **Arch:** `sudo pacman -S --needed python-gobject python-cairo gtk4 libadwaita poppler-glib`
- **Fedora:** `sudo dnf install python3-gobject python3-cairo gtk4 libadwaita poppler-glib`
- **Debian, Ubuntu:** `sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-poppler-0.18`
- **openSUSE:** `sudo zypper install python3-gobject python3-gobject-cairo typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 typelib-1_0-Poppler-0_18`

Then:

```sh
git clone https://github.com/MrGilfy/leggio.git && cd leggio
sudo make install PREFIX=/usr
```

`sudo make uninstall PREFIX=/usr` removes it again. Checks, releases and
packaging are described in [MAINTAINING.md](MAINTAINING.md).
