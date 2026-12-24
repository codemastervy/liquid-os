"""Checks that take seconds, for mistakes that otherwise show up hours into an
ISO build or only after booting it. Run: python3 -m unittest discover tests"""
import configparser
import importlib.util
import os
import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OVERLAY = ROOT / "livebuild-overlay"
CHROOT = OVERLAY / "includes.chroot"
HOOKS = sorted((OVERLAY / "hooks").iterdir())

spec = importlib.util.spec_from_file_location("wallpaper", ROOT / "scripts/generate-wallpaper.py")
wallpaper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wallpaper)


def shell_vars(path):
    out = subprocess.run(["sh", "-c", f'set -a; . "{path}"; env'], capture_output=True, text=True,
                         check=True, env={"PATH": os.environ["PATH"]}).stdout
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def dconf():
    parser = configparser.ConfigParser(interpolation=None, comment_prefixes=("#",))
    parser.read(CHROOT / "etc/dconf/db/local.d/00-liquidos")
    return parser


class Hooks(unittest.TestCase):
    def test_named_so_live_build_runs_them(self):
        # config/hooks/*.chroot; anything else is skipped without a word.
        for hook in HOOKS:
            self.assertRegex(hook.name, r"^\d{4}-[a-z0-9-]+\.chroot$")

    def test_valid_sh_that_stops_on_errors(self):
        for hook in HOOKS:
            with self.subTest(hook.name):
                self.assertTrue(hook.read_text().startswith("#!/bin/sh\nset -e\n"))
                subprocess.run(["sh", "-n", str(hook)], check=True)

    def test_initramfs_is_rebuilt_last(self):
        self.assertIn("update-initramfs", HOOKS[-1].read_text())

    def test_extension_is_pinned_to_a_commit(self):
        text = (OVERLAY / "hooks/0200-blur-my-shell.chroot").read_text()
        self.assertRegex(text, r'COMMIT="[0-9a-f]{40}"')


class Branding(unittest.TestCase):
    def test_casper_uses_the_spelling_casper_reads(self):
        # BUILDSYSTEM instead of BUILD_SYSTEM once dropped the ISO to BusyBox.
        values = shell_vars(CHROOT / "etc/casper.conf")
        self.assertEqual(values["BUILD_SYSTEM"], "Ubuntu")
        self.assertTrue(values["FLAVOUR"])
        self.assertEqual(values["HOST"], (CHROOT / "etc/hostname").read_text().strip())

    def test_release_files_agree(self):
        release = shell_vars(CHROOT / "etc/os-release")
        lsb = shell_vars(CHROOT / "etc/lsb-release")
        self.assertEqual(release["VERSION_ID"], lsb["DISTRIB_RELEASE"])
        self.assertEqual(release["VERSION_CODENAME"], lsb["DISTRIB_CODENAME"])
        self.assertEqual(release["PRETTY_NAME"], lsb["DISTRIB_DESCRIPTION"])
        self.assertIn("ubuntu", release["ID_LIKE"].split())

    def test_automatic_security_updates_name_ubuntu(self):
        # Our own distro ID never matches ${distro_id}:noble-security.
        text = (CHROOT / "etc/apt/apt.conf.d/52liquidos-updates").read_text()
        self.assertIn('"origin=Ubuntu,archive=${distro_codename}-security"', text)


class Desktop(unittest.TestCase):
    def test_ubuntus_own_extensions_stay_enabled(self):
        enabled = dconf()["org/gnome/shell"]["enabled-extensions"]
        for uuid in ("blur-my-shell@aunetx", "ubuntu-dock@ubuntu.com", "ding@rastersoft.com"):
            self.assertIn(uuid, enabled)

    def test_wallpaper_paths_are_ones_the_build_writes(self):
        written = {f"/{wallpaper.BACKGROUNDS}/{wallpaper.filename(p)}" for p in wallpaper.PALETTES}
        used = re.findall(r"file://([^']+)", (CHROOT / "etc/dconf/db/local.d/00-liquidos").read_text())
        used += re.findall(r'GRUB_BACKGROUND="([^"]+)"', (CHROOT / "etc/default/grub").read_text())
        self.assertEqual(len(used), 4)
        self.assertLessEqual(set(used), written)

    def test_theme_in_dconf_is_one_the_hook_builds(self):
        theme = dconf()["org/gnome/desktop/interface"]["gtk-theme"].strip("'")
        self.assertIn(f"/usr/share/themes/{theme}\"", (OVERLAY / "hooks/0100-liquidos-theme.chroot").read_text())


class Wallpapers(unittest.TestCase):
    SIZE = (96, 54)

    def test_same_seed_same_picture(self):
        a, b, c = (wallpaper.paint(seed=s, size=self.SIZE).tobytes() for s in (1, 1, 2))
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_every_palette_paints_in_its_own_colours(self):
        pictures = {wallpaper.paint(p, size=self.SIZE).tobytes() for p in wallpaper.PALETTES}
        self.assertEqual(len(pictures), len(wallpaper.PALETTES))

    def test_all_writes_pictures_and_a_valid_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            wallpaper.main(["--all", "--size", "96x54", tmp])
            tree = ET.parse(Path(tmp) / wallpaper.PROPERTIES)
            files = [e.text for e in tree.iter("filename")]
            self.assertEqual(len(files), len(wallpaper.PALETTES))
            for name in files:
                self.assertTrue((Path(tmp) / name.lstrip("/")).is_file(), name)

    def test_bad_size_is_refused(self):
        with self.assertRaises(SystemExit), open(os.devnull, "w") as null:
            import contextlib
            with contextlib.redirect_stderr(null):
                wallpaper.main(["--size", "big", "x.png"])


class TryInQemu(unittest.TestCase):
    SCRIPT = ROOT / "scripts/try-in-qemu.sh"

    def run_script(self, *args, **env):
        return subprocess.run(["bash", str(self.SCRIPT), "--dry-run", *map(str, args)],
                              capture_output=True, text=True, env={**os.environ, **env})

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def parts(self, checksum):
        (self.dir / "L.iso.part-00").write_bytes(b"liquid ")
        (self.dir / "L.iso.part-01").write_bytes(b"os")
        (self.dir / "L.iso.sha256").write_text(f"{checksum}  L.iso\n")
        return self.dir / "L.iso.part-00", self.dir / "L.iso.part-01"

    def test_command(self):
        iso = self.dir / "a b.iso"
        iso.write_bytes(b"x")
        result = self.run_script(iso)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("-m 4096", result.stdout)
        self.assertIn("a\\ b.iso", result.stdout)

    def test_joins_and_checks_parts(self):
        import hashlib
        result = self.run_script(*self.parts(hashlib.sha256(b"liquid os").hexdigest()))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.dir / "L.iso").read_bytes(), b"liquid os")

    def test_damaged_parts_leave_nothing_behind(self):
        result = self.run_script(*self.parts("0" * 64))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing or damaged", result.stderr)
        self.assertEqual(list(self.dir.glob("L.iso")) + list(self.dir.glob("*.partial")), [])

    def test_errors_are_plain(self):
        self.assertEqual(self.run_script().returncode, 2)
        self.assertIn("no such file", self.run_script(self.dir / "none.iso").stderr)


if __name__ == "__main__":
    unittest.main()
