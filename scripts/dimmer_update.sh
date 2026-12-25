#!/usr/bin/env bash
# Update the dimmer firmware over its own Wi-Fi network, then go back to the old network.
#
# Usage: scripts/dimmer_update.sh [IMAGE.bin]
#
# Needs NetworkManager (nmcli) and the secrets DIMMER_AP_PASS and DIMMER_OTA_KEY, from the
# environment or from firmware/esp32c3-dimmer/ota.env. Reboot the dimmer first.
# The current firmware has the update switched off: flash over USB.
# The laptop loses its normal network for about a minute. The old network comes back
# also when the update fails. See docs/hardware_v1/dimmer_ota.md.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
env_file="$root/firmware/esp32c3-dimmer/ota.env"
image=${1:-$root/firmware/esp32c3-dimmer/target/dimmer.bin}
host=192.168.71.1
ssid=dimmer-update
temp=dimmer-update-tmp

# The environment wins over the file, as in the firmware build.
read_secret() {
    local name=$1
    if [[ -n "${!name:-}" ]]; then
        printf '%s' "${!name}"
    elif [[ -f $env_file ]]; then
        sed -n "s/^$name=//p" "$env_file" | head -n 1
    fi
}
ap_pass=$(read_secret DIMMER_AP_PASS)
export DIMMER_OTA_KEY=$(read_secret DIMMER_OTA_KEY)
[[ -n $ap_pass && -n $DIMMER_OTA_KEY ]] || { echo "set DIMMER_AP_PASS and DIMMER_OTA_KEY" >&2; exit 2; }
[[ -f $image ]] || { echo "no image: $image" >&2; exit 2; }

dev=$(nmcli -t -f DEVICE,TYPE device | awk -F: '$2=="wifi" {print $1; exit}')
[[ -n $dev ]] || { echo "no Wi-Fi device" >&2; exit 2; }
old=$(nmcli -t -f NAME,DEVICE connection show --active | awk -F: -v d="$dev" '$2==d {print $1; exit}')

restore() {
    nmcli connection delete "$temp" >/dev/null 2>&1 || true
    if [[ -n $old ]]; then
        echo "back to $old"
        nmcli connection up "$old" >/dev/null || echo "could not rejoin $old: join it by hand" >&2
    fi
}
trap restore EXIT

nmcli connection delete "$temp" >/dev/null 2>&1 || true
# The password is on this command line for a moment. The network is only up for the update window.
nmcli connection add type wifi ifname "$dev" con-name "$temp" ssid "$ssid" \
    802-11-wireless.hidden yes \
    wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$ap_pass" \
    connection.autoconnect no ipv4.method auto >/dev/null
nmcli --wait 30 connection up "$temp" >/dev/null
cd "$root"
uv run python3 scripts/dimmer_ota.py "$host" "$image"
