#!/bin/sh
# Build dist/lan-overview_<version>_all.deb (needs only dpkg-deb).
set -eu
cd "$(dirname "$0")/.."
version=$(python3 -c 'import lan_overview; print(lan_overview.__version__)')
out="${1:-dist}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
pkg="$work/lan-overview_${version}_all"

install -d "$pkg/DEBIAN" "$pkg/usr/lib/lan-overview/lan_overview" "$pkg/usr/share/lan-overview/static" \
    "$pkg/usr/bin" "$pkg/usr/lib/systemd/system" "$pkg/etc/default" "$pkg/etc/lan-overview/icons" \
    "$pkg/usr/share/doc/lan-overview"
install -m 644 lan_overview/*.py "$pkg/usr/lib/lan-overview/lan_overview/"
install -m 644 static/* "$pkg/usr/share/lan-overview/static/"
install -m 755 packaging/lan-overview "$pkg/usr/bin/lan-overview"
install -m 644 packaging/lan-overview.service "$pkg/usr/lib/systemd/system/"
install -m 644 packaging/default "$pkg/etc/default/lan-overview"
install -m 644 README.md CHANGELOG.md config.example.json packaging/nginx-example.conf "$pkg/usr/share/doc/lan-overview/"
install -m 755 packaging/postinst packaging/prerm packaging/postrm "$pkg/DEBIAN/"
echo /etc/default/lan-overview > "$pkg/DEBIAN/conffiles"
size=$(du -sk --exclude=DEBIAN "$pkg" | cut -f1)
sed -e "s/@VERSION@/$version/" -e "s/@SIZE@/$size/" packaging/control > "$pkg/DEBIAN/control"

mkdir -p "$out"
dpkg-deb --root-owner-group -Zxz --build "$pkg" "$out/" >/dev/null
echo "$out/lan-overview_${version}_all.deb"
