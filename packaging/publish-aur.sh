#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pkgname="waycast"
WORK="${WAYCAST_AUR_DIR:-$(mktemp -d)/$pkgname}"
url="ssh://aur@aur.archlinux.org/${pkgname}.git"

if ! git clone "$url" "$WORK"; then
  echo "Could not clone $url"
  echo "Ensure your AUR account has an SSH key registered, and that the package name is available."
  echo "New packages: push to a new AUR repo with this script, or create it in the AUR web UI first."
  exit 1
fi

cp "$REPO/packaging/PKGBUILD" "$WORK/PKGBUILD"
cp "$REPO/packaging/.SRCINFO" "$WORK/.SRCINFO"

cd "$WORK"
git add PKGBUILD .SRCINFO
if git diff --cached --quiet; then
  echo "AUR package is already up to date"
  exit 0
fi

pkgver="$(awk -F= '/^pkgver=/{print $2}' PKGBUILD)"
pkgrel="$(awk -F= '/^pkgrel=/{print $2}' PKGBUILD)"
git commit -m "waycast ${pkgver}-${pkgrel}"
git push
echo "published waycast ${pkgver}-${pkgrel} to the AUR"
