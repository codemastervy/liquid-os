#!/bin/bash
#
# Boot a Liquid OS ISO in QEMU, without touching your disk.
#
#   scripts/try-in-qemu.sh Liquid-OS.iso              live session
#   scripts/try-in-qemu.sh Liquid-OS-*.iso.part-00    joins and checks the parts first
#   scripts/try-in-qemu.sh --disk test.qcow2 Liquid-OS.iso
#                                                     adds a 30 GB test disk to install to
#   scripts/try-in-qemu.sh --dry-run Liquid-OS.iso    print the command only
#
# MEMORY (MB) and CPUS can be set in the environment. GNOME Shell without a real
# GPU needs 4 GB; with less it stops at "Oh no! Something has gone wrong."
set -euo pipefail

usage() { sed -n '3,13p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
die() { echo "error: $*" >&2; exit 1; }

MEMORY="${MEMORY:-4096}"
CPUS="${CPUS:-2}"
disk="" dry="" image=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage ;;
    --dry-run) dry=1 ;;
    --disk) [ $# -ge 2 ] || die "--disk needs a file name"; disk="$2"; shift ;;
    -*) echo "unknown option: $1" >&2; usage 2 >&2 ;;
    # A glob over the parts gives several names; the first one is enough.
    *) [ -n "$image" ] || image="$1" ;;
  esac
  shift
done
[ -n "$image" ] || usage 2 >&2
[ -f "$image" ] || die "no such file: $image"
[[ "$MEMORY" =~ ^[0-9]+$ ]] || die "MEMORY must be a number of megabytes"
[ "$MEMORY" -ge 4096 ] || echo "warning: under 4096 MB the desktop usually fails to start" >&2

sha256() { if command -v sha256sum >/dev/null; then sha256sum; else shasum -a 256; fi | cut -d' ' -f1; }

if [[ "$image" == *.iso.part-* ]]; then
  iso="${image%.part-*}"
  sums="$iso.sha256"
  [ -f "$sums" ] || die "download $(basename "$sums") too, so the parts can be checked"
  if [ ! -f "$iso" ]; then
    echo "Joining the parts into $iso"
    cat "$iso".part-* > "$iso.partial"
    if [ "$(sha256 < "$iso.partial")" != "$(cut -d' ' -f1 "$sums")" ]; then
      rm -f "$iso.partial"
      die "the joined file does not match $(basename "$sums"): a part is missing or damaged"
    fi
    mv "$iso.partial" "$iso"
    echo "Checksum matches."
  fi
  image="$iso"
fi

# shellcheck disable=SC2054  # QEMU wants the commas
args=(-m "$MEMORY" -smp "$CPUS" -cdrom "$image" -boot d
      -vga virtio -device qemu-xhci -device usb-tablet
      -nic user,model=virtio-net-pci -name "Liquid OS")
# Hardware acceleration, where this computer has it for x86-64 guests.
if [ -w /dev/kvm ]; then
  args+=(-accel kvm -cpu host)
elif [ "$(uname -sm)" = "Darwin x86_64" ]; then
  args+=(-accel hvf -cpu host)
else
  args+=(-cpu max)
  echo "No hardware acceleration here: expect several minutes to reach the desktop." >&2
fi
if [ -n "$disk" ]; then
  if [ ! -f "$disk" ] && [ -z "$dry" ]; then
    qemu-img create -q -f qcow2 "$disk" 30G
  fi
  args+=(-drive "file=$disk,format=qcow2,if=virtio")
fi

if [ -n "$dry" ]; then
  printf '%q ' qemu-system-x86_64 "${args[@]}"; echo
  exit
fi
command -v qemu-system-x86_64 >/dev/null || die "QEMU is not installed (apt install qemu-system-x86, or brew install qemu)"
exec qemu-system-x86_64 "${args[@]}"
