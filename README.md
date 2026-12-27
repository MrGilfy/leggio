<div align="center">
  <img src="data/icons/hicolor/scalable/apps/io.github.mrgilfy.leggio.svg" alt="" width="112">
  <h1>Leggio</h1>
  <p>Read sheet music PDFs from a screen on your music stand.</p>
  <p>
    <a href="https://github.com/MrGilfy/leggio/releases/latest"><img src="https://img.shields.io/github/v/release/MrGilfy/leggio" alt="Latest release"></a>
    <a href="https://github.com/MrGilfy/leggio/actions/workflows/ci.yml"><img src="https://github.com/MrGilfy/leggio/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
    <a href="LICENSE"><img src="https://img.shields.io/github/license/MrGilfy/leggio" alt="License: GPL-3.0-or-later"></a>
  </p>
  <p>
    <a href="https://flathub.org/apps/io.github.mrgilfy.leggio"><img width="200" src="https://flathub.org/api/badge?locale=en" alt="Get it on Flathub"></a>
  </p>
</div>

![Turning pages in a Beethoven sonata](data/screenshots/page-turns.gif)

Leggio keeps a library of your sheet music PDFs, with search, tags and
setlists. Scores open fullscreen with the white margins cut off, and pages
turn instantly by tap, swipe, keyboard or Bluetooth pedal. You can draw on
a score, jump to a D.S. or coda with one tap, bookmark long scores and
export them as PDFs, and your PDF files are never changed.

<p align="center">
  <img src="data/screenshots/library.png" alt="Your sheet music library with tags and setlists" width="49%">
  <img src="data/screenshots/viewer.png" alt="Draw on your scores and add musical symbols" width="49%">
</p>
<p align="center">
  <img src="data/screenshots/overview.png" alt="All pages of a score with bookmarks" width="49%">
  <img src="data/screenshots/viewer-night.png" alt="Night mode for dark stages" width="49%">
</p>

## Install

**Flathub.** For most Linux distributions:

```sh
flatpak install flathub io.github.mrgilfy.leggio
```

The Flatpak can only see the files you give it: add your score folders in
Preferences, and open single PDFs from your file manager. Its settings and
library live in `~/.var/app/io.github.mrgilfy.leggio/`.

**Arch Linux.** From the AUR, or `leggio-git` for the newest code:

```sh
yay -S leggio
```

**Flatpak bundle.** If you can't use Flathub, each
[release](https://github.com/MrGilfy/leggio/releases/latest) has a
`leggio-<version>.flatpak` to install with `flatpak install --user`.

Already using the bundle? Flathub has the same app ID, so you can switch
without losing your library. Remove the bundle, keeping its data, then
install from Flathub:

```sh
flatpak uninstall --user io.github.mrgilfy.leggio
flatpak install flathub io.github.mrgilfy.leggio
```

If you come from 0.4.0 or older, Leggio shows a banner for each library
folder it can no longer open; choose the folder again and its scores come
back with their annotations. From 0.3.0 or older, the app ID was
`io.github.MrGilfy.Leggio`, so first move your library across with
`mv ~/.var/app/io.github.MrGilfy.Leggio ~/.var/app/io.github.mrgilfy.leggio`
and uninstall the old ID.

**From source.** Install Python 3.11+, PyGObject, pycairo, GTK 4,
libadwaita and poppler-glib, then:

```sh
# Arch: sudo pacman -S --needed python-gobject python-cairo gtk4 libadwaita poppler-glib
# Fedora: sudo dnf install python3-gobject python3-cairo gtk4 libadwaita poppler-glib
# Debian, Ubuntu: sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-poppler-0.18
# openSUSE: sudo zypper install python3-gobject python3-gobject-cairo typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 typelib-1_0-Poppler-0_18
git clone https://github.com/MrGilfy/leggio.git && cd leggio
sudo make install PREFIX=/usr
```

## Controls

| Action | Touch | Keyboard |
|---|---|---|
| Next page | Tap right third, swipe left | `→` `Space` `PageDown` |
| Previous page | Tap left third, swipe right | `←` `Backspace` `PageUp` |
| Show or hide controls | Tap the centre | `M` |
| Zoom | Pinch | `+` `-` `0` |
| Draw, crop, rotate, export a PDF | Buttons in the top bar | `A` `C` `R` `E` |
| Half-page turns, two-page spread, night mode | Buttons in the top bar | `H` `D` `N` |
| Follow a jump link, then go back | Tap its marker, then Back | `J` `B` |
| Pages and bookmarks, add a bookmark | Grid button in the top bar | `G` `K` |
| Leave or enter fullscreen | | `F11` |
| Back to the library | Back button | `Esc` |

Maintainers: see [docs/MAINTAINING.md](docs/MAINTAINING.md).

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
