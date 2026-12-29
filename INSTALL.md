# Install Ink/Burn

[Back to the README](README.md)

With pictures, in the wiki: [Windows](https://github.com/lgiuliani/InkBurn/wiki/Install-on-Windows),
[Linux](https://github.com/lgiuliani/InkBurn/wiki/Install-on-Linux),
[macOS](https://github.com/lgiuliani/InkBurn/wiki/Install-on-macOS).

## What you need

- **Inkscape 1.4** or later, on Windows, Linux or macOS. Everything Ink/Burn uses comes with it.
  **On Linux, do not use the AppImage** of Inkscape 1.4 to 1.4.4: its Python 3.8 is too old, Ink/Burn
  needs 3.10. Take the package of your distribution, or Flatpak.
- **A laser that runs GRBL 1.1.** Ink/Burn is developed with a Sculpfun S10.
- **A program that sends G-code**, such as [LaserGRBL](https://lasergrbl.com).

## Install

1. Download `InkBurn.zip` from the [latest release](https://github.com/lgiuliani/InkBurn/releases/latest),
   and unzip it.
2. Copy the whole `InkBurn` folder into the extensions folder of Inkscape. Inkscape shows its place in
   *Edit > Preferences > System*, on the line *User extensions*. It is usually:
   - **Windows**: `%APPDATA%\inkscape\extensions\`
   - **Linux**: `~/.config/inkscape/extensions/`
   - **macOS**: `~/Library/Application Support/org.inkscape.Inkscape/config/inkscape/extensions/`
3. Restart Inkscape. The commands are in *Extensions > Ink/Burn*.

Then [describe your machine](README.md#your-first-engraving) before the first engraving.

## Update

Your settings are in the folder of the extension, so keep them before you replace it:

1. Copy `inkburn.ini` (settings) and `materials.json` (materials) somewhere else.
2. Replace the folder with the new version.
3. Put both files back, and restart Inkscape.

Files of older versions still work. The jobs are in your drawings: they are not affected.

## Remove

Delete the folder of the extension, then the cache: `%LOCALAPPDATA%\InkBurn\cache` on Windows,
`~/.cache/InkBurn` on Linux. This cache, about 7 MB, makes the windows open faster. It can be deleted at
any time.

## If something goes wrong

**The Ink/Burn menu is missing.** Check that the folder is in the place shown by Inkscape, then
restart Inkscape.

**A command says `SyntaxError: invalid syntax`.** Python is too old: you probably use the AppImage of
Inkscape. See [What you need](#what-you-need).

**A command says that `PIL` is missing.** This can happen on some Linux distributions. Install their
Pillow package (`python3-pil` on Debian and Ubuntu).

**The menus are in the wrong language.** They follow *Edit > Preferences > Interface* and exist in
English and French. Restart Inkscape after a change.
