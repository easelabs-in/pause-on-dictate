#!/usr/bin/env bash
# Installs pod (pause-on-dictate) on Linux:
#   curl -fsSL https://raw.githubusercontent.com/easelabs-in/pause-on-dictate/main/install.sh | bash
# Safe to run again; that is also how you update.
# POD_SOURCE=DIR installs from a local copy instead of downloading.
set -euo pipefail

REPO=https://github.com/easelabs-in/pause-on-dictate

die() { echo "pod install: $*" >&2; exit 1; }

install_packages() {
    local c missing=""
    for c in playerctl pactl gcc make python3 curl tar; do
        command -v "$c" >/dev/null || missing+=" $c"
    done
    [[ -f /usr/include/linux/input-event-codes.h ]] || missing+=" linux-headers"
    [[ -z "$missing" ]] && return
    echo "Installing missing tools:$missing"
    if command -v apt-get >/dev/null; then
        sudo apt-get update -qq &&
            sudo apt-get install -y -qq playerctl pulseaudio-utils build-essential python3 curl
    elif command -v dnf >/dev/null; then
        sudo dnf install -y -q playerctl pulseaudio-utils gcc make kernel-headers python3 curl tar
    elif command -v pacman >/dev/null; then
        sudo pacman -S --needed --noconfirm playerctl libpulse base-devel python curl
    else
        die "install these yourself, then run this again:$missing"
    fi || die "could not install packages (see above)"
}

main() {
    [[ "$(uname -s)" == Linux ]] || die "only Linux is supported for now"
    ((EUID)) || die "run this as yourself, not with sudo"
    command -v systemctl >/dev/null || die "systemd is required"
    local bin="$HOME/.local/bin/pod"
    [[ ! -e "$bin" ]] || grep -q pause-on-dictate "$bin" 2>/dev/null ||
        die "$bin already exists and is another program"

    install_packages

    local src=${POD_SOURCE:-}
    if [[ -z "$src" ]]; then
        tmp=$(mktemp -d)
        trap 'rm -rf "$tmp"' EXIT
        curl -fsSL "$REPO/archive/refs/heads/main.tar.gz" | tar -xz -C "$tmp" --strip-components=1 ||
            die "download failed"
        src=$tmp
    fi
    make -s -C "$src" install

    # Needed to read the dictation shortcut from the keyboard.
    local user relogin=""
    user=$(id -un)
    if ! id -nG "$user" | grep -qw input; then
        echo "Adding $user to the 'input' group, so pod can read your shortcut."
        echo "(Your other programs can then read the keyboard too.)"
        sudo usermod -aG input "$user" ||
            die "installed, but run this yourself: sudo usermod -aG input $user"
    fi
    id -nG | grep -qw input || relogin=1

    echo
    echo "Done."
    [[ -z "$relogin" ]] || echo "Now log out and back in."
    [[ ":$PATH:" == *":$HOME/.local/bin:"* ]] ||
        echo "~/.local/bin is not on your PATH yet; a new login usually adds it."
    [[ "$(command -v pod || echo "$bin")" == "$bin" ]] ||
        echo "Warning: another 'pod' comes first: $(command -v pod)"
    echo "Check: pod doctor"
    echo "Top-bar icon (optional): pod icon on"
    echo "Browser extension (optional): pod setup"
}

main "$@"   # last line, so a cut-off download runs nothing
