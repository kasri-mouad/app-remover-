#!/bin/sh
set -e
cd "$(dirname "$0")"
V=1.0.0
R=build/root
rm -rf build
install -Dm755 src/app-remover.py $R/usr/lib/app-remover/app-remover.py
install -Dm644 src/core.py        $R/usr/lib/app-remover/core.py
install -Dm755 src/helper         $R/usr/lib/app-remover/helper
mkdir -p $R/usr/bin $R/usr/share/applications $R/usr/share/icons/hicolor/scalable/apps $R/usr/share/polkit-1/actions $R/DEBIAN
ln -s ../lib/app-remover/app-remover.py $R/usr/bin/app-remover

cat > $R/usr/share/applications/app-remover.desktop <<E
[Desktop Entry]
Type=Application
Name=App Remover
Comment=See installed apps and delete them completely
Exec=app-remover
Icon=app-remover
Terminal=false
Categories=System;Utility;
E

cat > $R/usr/share/icons/hicolor/scalable/apps/app-remover.svg <<E
<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
<rect width="64" height="64" rx="14" fill="#c01c28"/>
<g fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" stroke-linejoin="round">
<path d="M15 19h34M25 19v-6h14v6M20 19l3 32h18l3-32M28 28v14M36 28v14"/></g></svg>
E

cat > $R/usr/share/polkit-1/actions/local.appremover.policy <<E
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1.0/policyconfig.dtd">
<policyconfig>
  <action id="local.appremover.remove">
    <description>Delete an application</description>
    <message>Enter your password to delete this app</message>
    <defaults><allow_any>auth_admin</allow_any><allow_inactive>auth_admin</allow_inactive><allow_active>auth_admin</allow_active></defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/lib/app-remover/helper</annotate>
  </action>
</policyconfig>
E

cat > $R/DEBIAN/control <<E
Package: app-remover
Version: $V
Section: utils
Priority: optional
Architecture: all
Depends: python3, python3-gi, gir1.2-gtk-3.0, pkexec | policykit-1, xdg-utils
Installed-Size: $(du -sk $R/usr | cut -f1)
Maintainer: Personal use <user@localhost>
Description: List installed apps and delete them completely
 Shows every app in the menu with its folder, size and package type,
 and removes it together with its settings and cache.
E
find $R -type d -exec chmod 755 {} +
dpkg-deb --root-owner-group --build $R build/app-remover_${V}_all.deb
