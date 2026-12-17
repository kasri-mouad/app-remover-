# App Remover

A simple app for Linux (made on Linux Mint, XFCE/Cinnamon style) that shows the apps installed on your PC
and lets you **delete an app completely**: the app itself, the dependencies only it used, and its settings and cache.

Made to help beginners remove apps and see details about them.

![Screenshot](docs/screenshot.png)

## Features
- Lists the apps in your menu (not every package), with search, type filter and "biggest first" sorting
- Shows app name, folder path, size and package type (Deb/APT, Flatpak, Snap, AppImage, manual install)
- **Delete** button with a confirmation window that lists exactly what will be removed
- You choose which settings/cache folders to delete or keep
- System parts of your desktop are locked and cannot be deleted by mistake

## Install
Download `app-remover_1.0.0_all.deb` from the **Releases** page, then:

```
sudo apt install ./app-remover_1.0.0_all.deb
```

Open **App Remover** from your menu. It asks for your password only when it needs to uninstall something.

## Warning
Delete is **permanent**. Nothing goes to the Trash. Read the confirmation window before you click
"Delete permanently". Use at your own risk.

It was tested on Ubuntu 24.04 with Deb apps, AppImages and manual installs.
Flatpak and Snap support is **not tested yet**.

## Build from source
Needs Python 3, GTK 3 (`python3-gi`) and `dpkg-deb`.

```
sh build.sh
```

The package is created in `build/`.

## How it works
- `src/app-remover.py` – the window
- `src/core.py` – finds apps and works out what to delete, including the safety rules
- `src/helper` – small program that runs as root (through `pkexec`) to uninstall

## License
MIT
