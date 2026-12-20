# People Organizer 1.10.3-1
Developer/distributor: Sean Ax — axxxlabs@gmail.com — Orange County, California, USA.

## Native Termux
Stop any running ZIP-release instance (Ctrl+C); back up the existing private library data directory and keep your original photos. From Downloads:

```sh
termux-setup-storage
pkg update
pkg install x11-repo
pkg update
cd "$HOME/storage/downloads"
apt install ./people-organizer_1.10.3-1_termux_all.deb
people-organizer --version
people-organizer check
people-organizer start --confirm-consent
```

Use `--confirm-consent` only when you have authorization and consent for biometric grouping of the library. Default folder `/sdcard/Pictures`; default weights `~/.cache/termux-face-grouper/{yunet,sface}.onnx`; default DB `~/.local/share/people-organizer/library.sqlite3`. Same paths as the original Termux launcher. If you used other settings, pass the original `--folder`, `--detector`, `--recognizer`, `--db` and `--port` values. Do not run both versions at once. Your existing `facial.sh` is not overwritten; use the new command instead, or edit your launcher after backing it up. APT may install or update missing native dependencies; no pip compilation is performed by the package. Check the APT transaction before accepting, especially on low storage.

## Debian / Ubuntu
Targeted to Debian 13 and Ubuntu 26.04 or compatible distributions providing Python >=3.10, Pillow >=10 and OpenCV >=4.8. Ubuntu may require Universe. Install as administrator; run as regular user:

```sh
sudo apt update
sudo apt install ./people-organizer_1.10.3-1_debian_all.deb
people-organizer check
people-organizer start --confirm-consent
```

Default photo folder `~/Pictures`. Fresh installations need compatible YuNet and SFace ONNX files (not bundled); see the Requirements page or upstream https://github.com/opencv/opencv_zoo. Existing SFace weights must match the database digest. Override paths with command options. Older distro packages may not satisfy the declared dependency versions; do not force installation or mix repositories. Source ZIP remains available for independently configured Python environments.

## Commands
- `people-organizer --version`
- `people-organizer check [--folder PATH --detector PATH --recognizer PATH --db PATH]` (read-only)
- `people-organizer models install all` / `status all` / `check all` (optional object weights)
- `people-organizer start --confirm-consent [--folder PATH --detector PATH --recognizer PATH --db PATH --port 8771]`
- `people-organizer reset-admin-password [--db PATH]` (stop server first)

Open http://127.0.0.1:8771/ and log in as admin. First run prompts for a password. Hosted Requirements page: /requirements.html. Server stays loopback-only; no systemd service or automatic startup.

## Remove or upgrade
Stop the server before running APT. `apt remove people-organizer` (Termux) or `sudo apt remove people-organizer` (Debian/Ubuntu). A future release can be installed with `apt install ./new-package.deb` on the matching platform. The package never deletes home-directory models, source ZIPs, images, the main library database or training database. Back up the whole data directory with the server stopped; do not delete WAL/SHM files manually.

## Optional dependencies
PicImageSearch is not a package dependency. Existing installation in the distribution Python will be reused. To use an isolated optional environment, create a venv with system site packages using the appropriate distribution Python and install optional packages into that environment. On Debian, `python3-venv` may need installation. On Termux, reuse native python-lxml; do not reinstall OpenCV from pip. Launch the venv interpreter directly with the installed `po_cli.py` (under `/usr/lib/people-organizer` or `$PREFIX/lib/people-organizer`). No automatic provider requests occur at install. The optional search workflow is for authorized non-person image provenance.

## Distribution notes
The two .deb files are architecture-independent application source packages with platform-specific paths and native dependencies. They are locally built unsigned packages, not official APT repository releases. Third-party models, datasets and Python packages are not embedded and retain upstream licenses. Project developer/distributor details are descriptive; no new license terms are inferred. The package does not ship private photos, database files, credentials or caches.

## Source ZIP alternative
Extract the ZIP and run `python po_cli.py --help` from the extracted folder. Replace `people-organizer` in the commands above with `python po_cli.py`. The original `start.sh` and direct `object_models.py` commands remain supported. On Debian/Ubuntu, use `python3` instead if `python` is unavailable.
