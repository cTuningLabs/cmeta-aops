#!/bin/sh
# upgrade-os --release on Jetson Linux (NVIDIA's L4T on a Jetson), run as root: NVIDIA's own way to a newer release of
# the same major - "To update to new minor release" of the Jetson Linux Developer Guide (R32.7, "Updating a Jetson
# Device", read 2026-12-25): the release in the two deb lines of nvidia-l4t-apt-source.list, apt update, apt
# dist-upgrade with NVIDIA's updated configuration files taken (its "reply Y"), then a reboot (upgrade-os --reboot).
# Only NVIDIA's packages take NVIDIA's files; every other package keeps the files of this machine, as upgrade-os
# always does. The file before the change is kept in /var/backups.
#
#   sh jetson-upgrade.sh r32.7

set -e

B="$1"
F=/etc/apt/sources.list.d/nvidia-l4t-apt-source.list

case "$B" in
    r[0-9]*.[0-9]*) ;;
    *) echo "jetson-upgrade: not a release of NVIDIA's apt server: $B" >&2; exit 2 ;;
esac

if [ ! -f "$F" ]; then
    echo "jetson-upgrade: $F is not there - not Jetson Linux, or its apt source was removed" >&2
    exit 2
fi

# the apt source: both lines (common and the SoC's), the file before kept
cp -p "$F" "/var/backups/nvidia-l4t-apt-source.list.before-$B"
sed -i -E "s#^(deb https://repo\.download\.nvidia\.com/jetson/[a-z0-9]+) r[0-9]+\.[0-9]+ main#\1 $B main#" "$F"
if ! grep -q " $B main" "$F"; then
    echo "jetson-upgrade: $F does not name $B after the change" >&2
    exit 3
fi
echo "jetson-upgrade: $F now names $B"

export DEBIAN_FRONTEND=noninteractive
apt-get update

# NVIDIA's packages first, with NVIDIA's configuration files
P=$(dpkg-query -W -f='${db:Status-Abbrev} ${Package}\n' 'nvidia-l4t-*' 2> /dev/null | awk '$1 == "ii" {print $2}')
if [ -n "$P" ]; then
    apt-get -y -o Dpkg::Options::=--force-confnew install --only-upgrade $P
fi

# then everything else, keeping this machine's configuration files
apt-get -y -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold dist-upgrade
echo "jetson-upgrade: done - $(head -n 1 /etc/nv_tegra_release)"
