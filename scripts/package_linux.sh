#!/usr/bin/env bash
# Run on native Ubuntu with rpm and cpio after verifying the release archive.
set -euo pipefail
[[ $# == 2 ]] || { echo "Usage: bash scripts/package_linux.sh STAGING DIST" >&2; exit 2; }
stage=$(realpath -e "$1")
dist=$(realpath -e "$2")
version=0.4.0
arch=$(uname -m)
case "$arch" in
    x86_64) deb_arch=amd64 ;;
    aarch64) deb_arch=arm64 ;;
    *) echo "Unsupported architecture: $arch" >&2; exit 1 ;;
esac
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"

deb="dashdom_${version}-1_$deb_arch.deb"
deps='libc6 (>= 2.35), libgcc-s1'
install -Dm755 "$stage/dashdom" deb/usr/bin/dashdom
install -Dm644 "$stage/LICENSE" deb/usr/share/doc/dashdom/copyright
install -Dm644 "$stage/THIRD-PARTY-NOTICES.txt" deb/usr/share/doc/dashdom/THIRD-PARTY-NOTICES.txt
mkdir deb/DEBIAN
cat > deb/DEBIAN/control <<EOF
Package: dashdom
Version: $version-1
Architecture: $deb_arch
Section: web
Priority: optional
Maintainer: Datta Dhebe <63235313+DattaDhebe@users.noreply.github.com>
Homepage: https://github.com/DattaDhebe/dashdom
Depends: $deps
Description: Headless browser for AI agents with a JSON CLI and local MCP server
EOF
dpkg-deb --root-owner-group --build deb "$deb"
test "$(dpkg-deb -f "$deb" Package)" = dashdom
test "$(dpkg-deb -f "$deb" Version)" = "$version-1"
test "$(dpkg-deb -f "$deb" Architecture)" = "$deb_arch"
test "$(dpkg-deb -f "$deb" Depends)" = "$deps"
dpkg-deb -x "$deb" check-deb

# The release executable must survive rpmbuild without stripping or debug splitting.
cat > dashdom.spec <<EOF
%global debug_package %{nil}
%global __os_install_post %{nil}
%global _build_id_links none
Name: dashdom
Version: $version
Release: 1
Summary: Headless browser for AI agents
License: MIT
URL: https://github.com/DattaDhebe/dashdom
Requires: glibc >= 2.35
Requires: libgcc

%description
DashDOM provides a JSON CLI and a local MCP server with embedded JavaScript.

%install
install -Dm755 "%{_sourcedir}/dashdom" "%{buildroot}/usr/bin/dashdom"
install -Dm644 "%{_sourcedir}/LICENSE" "%{buildroot}/usr/share/licenses/dashdom/LICENSE"
install -Dm644 "%{_sourcedir}/THIRD-PARTY-NOTICES.txt" "%{buildroot}/usr/share/doc/dashdom/THIRD-PARTY-NOTICES.txt"

%files
/usr/bin/dashdom
%license /usr/share/licenses/dashdom
%doc /usr/share/doc/dashdom
EOF
rpmbuild -bb --define "_topdir $work" --define "_sourcedir $stage" dashdom.spec
rpm_file="RPMS/$arch/dashdom-$version-1.$arch.rpm"
test "$(rpm -qp --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}' "$rpm_file")" = "dashdom-$version-1.$arch"
rpm -qpR "$rpm_file" > requires
grep -Fx 'glibc >= 2.35' requires
grep -Fx 'libgcc' requires
mkdir check-rpm
rpm2cpio "$rpm_file" | (cd check-rpm && cpio -idm --quiet)

cmp "$stage/LICENSE" check-deb/usr/share/doc/dashdom/copyright
cmp "$stage/LICENSE" check-rpm/usr/share/licenses/dashdom/LICENSE
for root in check-deb check-rpm; do
    cmp "$stage/THIRD-PARTY-NOTICES.txt" "$root/usr/share/doc/dashdom/THIRD-PARTY-NOTICES.txt"
    cmp "$stage/dashdom" "$root/usr/bin/dashdom"
    test "$("$root/usr/bin/dashdom" --version)" = "dashdom $version"
done
cp "$deb" "$rpm_file" "$dist/"
