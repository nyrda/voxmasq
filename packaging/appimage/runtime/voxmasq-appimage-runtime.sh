#!/bin/sh
# The AppImage's launcher. One script, installed as bin/voxmasq,
# bin/voxmasq-overlay, bin/voxmasq-gui, and bin/qwen-live-worker in the
# AppDir, dispatching on its name. As voxmasq it runs the bundled Python CLI,
# opens the settings app when started without arguments, and implements the
# per-user installer and updater that the settings app runs: see
# packaging/appimage/README.md.
#
# Everything runs as the user. Nothing written here points into the AppImage's
# mount: the installed wrapper, desktop entry, service, and superkey all go
# through the extracted runtime's stable `current` link.
set -eu

APP_NAME=Voxmasq
APP_ID=tools.keymasq.Voxmasq
INTEGRATION_VERSION=1
ASSETS=share/voxmasq/appimage
RUNTIME_FILE_LIST=$ASSETS/runtime-files.txt
RELEASES_URL=https://github.com/nyrda/voxmasq/releases
DEFAULT_UPDATE_BASE_URL=$RELEASES_URL/latest/download
# shellcheck disable=SC2016 # the backquotes are for the reader
MARKER='# Managed by the Voxmasq AppImage; `voxmasq --uninstall` removes it.'

log() { printf '%s\n' "$*"; }
step() { printf '==> %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() {
	printf 'error: %s\n' "$*" >&2
	exit 1
}
usage_error() {
	printf 'error: %s\n' "$*" >&2
	exit 2
}

# The AppDir this script belongs to: bin/.. of its own path. Resolved, so a
# process started through runtime/current keeps its runtime across an update.
locate_appdir() {
	self=$0
	case $self in
		*/*) ;;
		*) self=$(command -v -- "$self" 2>/dev/null || true) ;;
	esac
	if [ -n "$self" ] && [ -d "$(dirname -- "$self")/../$ASSETS" ]; then
		APPDIR=$(cd -P -- "$(dirname -- "$self")/.." && pwd)
	elif [ -n "${APPDIR:-}" ] && [ -d "$APPDIR/$ASSETS" ]; then
		APPDIR=$(cd -P -- "$APPDIR" && pwd)
	else
		die "cannot find the Voxmasq runtime this launcher belongs to"
	fi
}

loader_path() {
	for candidate in "$1"/lib/ld-linux-x86-64.so.2 "$1"/lib/ld-linux-aarch64.so.1; do
		if [ -x "$candidate" ]; then
			printf '%s\n' "$candidate"
			return 0
		fi
	done
	return 1
}

python_path() {
	for candidate in "$1"/shared/bin/python3.* "$1"/shared/bin/python3; do
		if [ -x "$candidate" ] && [ ! -d "$candidate" ]; then
			printf '%s\n' "$candidate"
			return 0
		fi
	done
	return 1
}

# The bundled fontconfig, which GTK and the overlay use, reads the host's
# configuration and fonts. A host without /etc/fonts gets the bundled
# configuration, which lists the usual font folders.
font_environment() {
	if [ -z "${FONTCONFIG_FILE:-}" ] && [ ! -f /etc/fonts/fonts.conf ]; then
		export FONTCONFIG_FILE="$APPDIR/$ASSETS/fonts.conf"
	fi
}

# The variables Voxmasq's own Python and GTK need. Only bundled programs get
# them: Voxmasq strips them for every program it starts (voxmasq/process.py),
# and nothing here exports LD_LIBRARY_PATH, so host tools stay untouched.
python_environment() {
	export PYTHONHOME="$APPDIR"
	unset PYTHONPATH
	export GI_TYPELIB_PATH="$APPDIR/lib/girepository-1.0"
	if [ -f "$APPDIR/lib/gdk-pixbuf-2.0/2.10.0/loaders.cache" ]; then
		export GDK_PIXBUF_MODULE_FILE="$APPDIR/lib/gdk-pixbuf-2.0/2.10.0/loaders.cache"
	fi
	if [ -d "$APPDIR/lib/gdk-pixbuf-2.0/2.10.0/loaders" ]; then
		export GDK_PIXBUF_MODULEDIR="$APPDIR/lib/gdk-pixbuf-2.0/2.10.0/loaders"
	fi
	if [ -d "$APPDIR/lib/gio/modules" ]; then
		export GIO_MODULE_DIR="$APPDIR/lib/gio/modules"
	fi
	if [ -d "$APPDIR/share/X11/xkb" ]; then
		export XKB_CONFIG_ROOT="$APPDIR/share/X11/xkb"
	fi
	# An unset XDG_DATA_DIRS means these two, which the host's icons, schemas,
	# and Vulkan drivers still need after the AppImage's own.
	export XDG_DATA_DIRS="$APPDIR/share:${XDG_DATA_DIRS:-/usr/local/share:/usr/share}"
	# The bundled OpenSSL looks where Arch keeps the CA bundle. Other
	# distributions keep it elsewhere, so point it at the host's own.
	if [ -z "${SSL_CERT_FILE:-}" ]; then
		for bundle in /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt \
			/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem /etc/ssl/ca-bundle.pem /etc/ssl/cert.pem; do
			if [ -f "$bundle" ]; then
				export SSL_CERT_FILE="$bundle"
				break
			fi
		done
	fi
	font_environment
	export VOXMASQ_APPDIR="$APPDIR"
	export VOXMASQ_QWEN_WORKER="$APPDIR/bin/qwen-live-worker"
	export VOXMASQ_OVERLAY="$APPDIR/bin/voxmasq-overlay"
	# The settings app, which `voxmasq gui` starts as a process of its own.
	export VOXMASQ_GUI="$APPDIR/bin/voxmasq-gui"
	export VOXMASQ_TOOLS_DIR="$APPDIR/bin"
	resolve_paths
	launch=$(launch_mode)
	case $launch in
		appimage) launcher=$APPIMAGE ;;
		installed) launcher=$wrapper ;;
		*) launcher=$APPDIR/bin/voxmasq ;;
	esac
	# The command the settings app runs for --install, --self-update, and the rest.
	export VOXMASQ_LAUNCHER="$launcher"
	# The voxmasq that the service and the Keymasq superkey run. The wrapper sets
	# it to itself. A loose AppImage names its own file, never its mount.
	if [ -z "${VOXMASQ_EXECUTABLE:-}" ]; then
		case $launch in
			appimage) VOXMASQ_EXECUTABLE=$APPIMAGE ;;
			*) [ ! -x "$wrapper" ] || VOXMASQ_EXECUTABLE=$wrapper ;;
		esac
		[ -z "${VOXMASQ_EXECUTABLE:-}" ] || export VOXMASQ_EXECUTABLE
	fi
	loader=$(loader_path "$APPDIR") || die "the bundled dynamic loader is missing from $APPDIR"
	python_bin=$(python_path "$APPDIR") || die "the bundled Python is missing from $APPDIR"
}

run_python() (
	python_environment
	exec "$loader" --library-path "$APPDIR/lib" "$python_bin" -P -s -B "$@"
)

# Python as the installed wrapper runs it, for what the service and superkey name.
run_python_as_wrapper() (
	VOXMASQ_EXECUTABLE=$wrapper
	export VOXMASQ_EXECUTABLE
	run_python "$@"
)

exec_python() {
	python_environment
	exec "$loader" --library-path "$APPDIR/lib" "$python_bin" -P -s -B "$@"
}

# The worker finds its ggml backend modules, and the overlay its Inter font,
# beside /proc/self/exe, which is the dynamic loader when it runs through one,
# so lib/voxmasq has its own copy.
exec_worker() {
	private=$APPDIR/lib/voxmasq
	# NixOS keeps its drivers' Vulkan manifests here, where only its own
	# patched loader looks.
	if [ -d /run/opengl-driver/share/vulkan ]; then
		export XDG_DATA_DIRS="${XDG_DATA_DIRS:-/usr/local/share:/usr/share}:/run/opengl-driver/share"
	fi
	exec "$private/ld-linux-x86-64.so.2" --library-path "$private:$APPDIR/lib" \
		"$private/qwen-live-worker" "$@"
}

# The overlay links only the C library. It loads fontconfig, the bundled one
# on this library path, only for characters Inter lacks, such as Chinese.
exec_overlay() {
	private=$APPDIR/lib/voxmasq
	font_environment
	exec "$private/ld-linux-x86-64.so.2" --library-path "$private:$APPDIR/lib" \
		"$private/voxmasq-overlay" "$@"
}

data_home() {
	case ${XDG_DATA_HOME:-} in
		/*) printf '%s\n' "$XDG_DATA_HOME" ;;
		*) printf '%s\n' "$HOME/.local/share" ;;
	esac
}

config_home() {
	case ${XDG_CONFIG_HOME:-} in
		/*) printf '%s\n' "$XDG_CONFIG_HOME" ;;
		*) printf '%s\n' "$HOME/.config" ;;
	esac
}

resolve_paths() {
	[ -n "${HOME:-}" ] || die "HOME is not set"
	# The wrapper names the data folder it was installed into, so maintenance
	# run through it acts on that installation whatever XDG_DATA_HOME says now.
	case ${VOXMASQ_APPIMAGE_DATA_HOME:-} in
		/*) data=$VOXMASQ_APPIMAGE_DATA_HOME ;;
		*) data=$(data_home) ;;
	esac
	install_root=$data/voxmasq
	runtime_root=$install_root/runtime
	current=$runtime_root/current
	bin_dir=${VOXMASQ_APPIMAGE_BIN_DIR:-$HOME/.local/bin}
	# The service, menu entry, and superkeys name the wrapper by this path.
	case $bin_dir in
		/*) ;;
		*) die "VOXMASQ_APPIMAGE_BIN_DIR must be an absolute path, not $bin_dir" ;;
	esac
	wrapper=$bin_dir/voxmasq
	desktop_file=$data/applications/$APP_ID.desktop
	lock_file=$install_root/.appimage.lock
}

launch_mode() {
	if [ -n "${APPIMAGE:-}" ] && [ -f "$APPIMAGE" ] && ! inside "$APPDIR" "$runtime_root"; then
		echo appimage
	elif [ -d "$current" ] && [ "$APPDIR" = "$(cd -P -- "$current" && pwd)" ]; then
		echo installed
	else
		echo runtime
	fi
}

inside() {
	[ -d "$2" ] || return 1
	root=$(cd -P -- "$2" && pwd)
	case $1 in
		"$root" | "$root"/*) return 0 ;;
	esac
	return 1
}

sh_quote() {
	printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

# Quoted for a desktop entry's Exec key, with the key's own escaping.
desktop_quote() {
	case $1 in
		*[!A-Za-z0-9/._+-]*)
			printf '"%s"' "$(printf '%s' "$1" | sed 's/[\\"`$]/\\\\&/g')"
			;;
		*) printf '%s' "$1" ;;
	esac
}

running_version() {
	sed -n 1p "$APPDIR/$ASSETS/version"
}

installed_version() {
	[ -f "$current/$ASSETS/version" ] && sed -n 1p "$current/$ASSETS/version"
}

current_runtime_id() {
	[ -L "$current" ] && readlink "$current"
	return 0
}

refuse_root() {
	if [ "$(id -u)" = 0 ] && [ "${VOXMASQ_APPIMAGE_ALLOW_ROOT:-0}" != 1 ]; then
		die "Voxmasq installs for the user who dictates, without root; run it without sudo"
	fi
}

missing_tools() {
	missing=
	for tool in "$@"; do
		command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
	done
	printf '%s\n' "${missing# }"
}

missing_download_tool() {
	command -v curl >/dev/null 2>&1 || command -v wget >/dev/null 2>&1 || echo curl
}

# Serializes install, update, and uninstall. Held on file descriptor 9 for the
# rest of the command, so the steps run by another runtime's launcher share it.
take_lock() {
	mkdir -p "$install_root"
	command -v flock >/dev/null 2>&1 || die "flock is required; install util-linux"
	exec 9>"$lock_file"
	flock -n 9 || die "another Voxmasq install, update, or uninstall is running"
}

write_file_atomic() {
	file_mode=$1
	destination=$2
	directory=$(dirname -- "$destination")
	mkdir -p "$directory"
	[ ! -L "$destination" ] || die "refusing to write through the link $destination"
	temporary=$(mktemp "$directory/.$(basename -- "$destination").XXXXXX") ||
		die "cannot write in $directory"
	if cat >"$temporary" && chmod "$file_mode" "$temporary" && mv -f "$temporary" "$destination"; then
		return 0
	fi
	rm -f "$temporary"
	die "failed to write $destination"
}

managed_file() {
	[ -f "$1" ] && [ ! -L "$1" ] && grep -Fqx "$MARKER" "$1"
}

wrapper_state() {
	if [ ! -e "$wrapper" ] && [ ! -L "$wrapper" ]; then
		echo missing
	elif managed_file "$wrapper"; then
		echo managed
	else
		echo foreign
	fi
}

check_wrapper_destination() {
	if [ "$(wrapper_state)" = foreign ]; then
		die "$wrapper exists and was not installed by the Voxmasq AppImage; remove it, or set VOXMASQ_APPIMAGE_BIN_DIR to install the command elsewhere"
	fi
}

# --- The extracted runtime -------------------------------------------------

runtime_missing() {
	rt_dir=$1
	for rt_name in voxmasq voxmasq-overlay voxmasq-gui qwen-live-worker; do
		[ -x "$rt_dir/bin/$rt_name" ] || { echo "bin/$rt_name"; return 0; }
	done
	[ -x "$rt_dir/lib/voxmasq/qwen-live-worker" ] || { echo "the Qwen worker"; return 0; }
	[ -x "$rt_dir/lib/voxmasq/voxmasq-overlay" ] || { echo "the overlay"; return 0; }
	loader_path "$rt_dir" >/dev/null || { echo "the dynamic loader"; return 0; }
	python_path "$rt_dir" >/dev/null || { echo "the Python runtime"; return 0; }
	for asset in version integration-version update-signing-key.asc settings-command "$APP_ID.desktop"; do
		[ -f "$rt_dir/$ASSETS/$asset" ] || { echo "$ASSETS/$asset"; return 0; }
	done
	runtime_file_missing "$rt_dir"
}

# A copy cut short, as by a full disk, can leave every checked path in place
# with other files missing or truncated, so every file is checked by size.
runtime_file_missing() {
	list=$1/$RUNTIME_FILE_LIST
	[ -f "$list" ] || { echo "$RUNTIME_FILE_LIST"; return 0; }
	entries=$(($(wc -l <"$list") - 1))
	[ "$(tail -n 1 "$list")" = "end $entries" ] || { echo "$RUNTIME_FILE_LIST"; return 0; }
	(
		cd "$1" &&
			find . -mindepth 2 \( -type f -o -type l \) ! -path "./$RUNTIME_FILE_LIST" -printf '%y %s %P\n'
	) | awk -v list="$list" '
		BEGIN {
			while ((getline line < list) > 0) {
				if (previous != "") wanted[previous] = 1
				previous = line
			}
		}
		{ delete wanted[$0] }
		END {
			for (entry in wanted) {
				sub(/^[^ ]* [^ ]* /, "", entry)
				print entry
				exit
			}
		}'
}

# Extracts APPIMAGE into runtime/SHA256 unless a complete copy is there. The
# extraction lands beside the runtimes and moves into place in one rename.
prepare_runtime() {
	appimage=$1
	sha=$2
	stale=
	target=$runtime_root/$sha
	if [ -d "$target" ] && [ ! -L "$target" ] && [ -z "$(runtime_missing "$target")" ]; then
		return 0
	fi
	mkdir -p "$runtime_root"
	# What an interrupted extraction left; the install lock is held.
	for leftover in "$runtime_root"/.extract.* "$runtime_root"/.stale.*; do
		[ ! -d "$leftover" ] || rm -rf "$leftover"
	done
	staging=$(mktemp -d "$runtime_root/.extract.XXXXXX") || die "cannot write in $runtime_root"
	# uruntime would extract the AppImage that TARGET_APPIMAGE names instead.
	if ! (cd "$staging" && env -u TARGET_APPIMAGE "$appimage" --appimage-extract >/dev/null); then
		rm -rf "$staging"
		die "failed to extract $appimage"
	fi
	extracted=
	for candidate in "$staging/AppDir" "$staging/squashfs-root"; do
		[ -d "$candidate" ] && extracted=$candidate && break
	done
	[ -n "$extracted" ] || {
		rm -rf "$staging"
		die "extracting $appimage produced no AppDir"
	}
	missing=$(runtime_missing "$extracted")
	if [ -n "$missing" ]; then
		rm -rf "$staging"
		die "the extracted runtime is missing $missing"
	fi
	integration=$(sed -n 1p "$extracted/$ASSETS/integration-version")
	if [ "$integration" != "$INTEGRATION_VERSION" ]; then
		rm -rf "$staging"
		die "this release uses a different install layout ($integration); download it from https://github.com/nyrda/voxmasq/releases and run it with --install"
	fi
	if [ -e "$target" ] || [ -L "$target" ]; then
		stale=$(mktemp -d "$runtime_root/.stale.XXXXXX")
		mv "$target" "$stale/"
	fi
	mv "$extracted" "$target" || {
		rm -rf "$staging"
		die "failed to move the runtime into $target"
	}
	rm -rf "$staging" ${stale:+"$stale"}
}

# Switches runtime/current in one rename.
activate_runtime() {
	link=$runtime_root/.current.$$
	rm -f "$link"
	ln -s "$1" "$link"
	mv -Tf "$link" "$current"
}

# Keeps the active runtime and the one before it, which a running settings app
# or daemon may still use until it restarts.
prune_runtimes() {
	for rt_entry in "$runtime_root"/*; do
		rt_name=${rt_entry##*/}
		case $rt_name in
			current | "$1" | "${2:-$1}") continue ;;
		esac
		# Only the runtimes the installer names after their AppImage's SHA-256.
		printf '%s\n' "$rt_name" | grep -Eqx '[0-9a-f]{64}' || continue
		[ -d "$rt_entry" ] && [ ! -L "$rt_entry" ] && rm -rf "$rt_entry"
	done
	for rt_entry in "$runtime_root"/.extract.* "$runtime_root"/.stale.* "$runtime_root"/.update.*; do
		[ -d "$rt_entry" ] && rm -rf "$rt_entry"
	done
	return 0
}

# --- Integration -------------------------------------------------------------

write_wrapper() {
	quoted_wrapper=$(sh_quote "$wrapper")
	quoted_runtime=$(sh_quote "$current")
	write_file_atomic 0755 "$wrapper" <<EOF
#!/bin/sh
$MARKER
VOXMASQ_EXECUTABLE=$quoted_wrapper
VOXMASQ_APPIMAGE_BIN_DIR=$(sh_quote "$bin_dir")
VOXMASQ_APPIMAGE_DATA_HOME=$(sh_quote "$data")
export VOXMASQ_EXECUTABLE VOXMASQ_APPIMAGE_BIN_DIR VOXMASQ_APPIMAGE_DATA_HOME
runtime=$quoted_runtime
if [ ! -x "\$runtime/bin/voxmasq" ]; then
	echo "error: the Voxmasq runtime is missing from \$runtime; run the AppImage with --install" >&2
	exit 1
fi
exec "\$runtime/bin/voxmasq" "\$@"
EOF
}

# The desktop entry and icons that come with the runtime, run through the wrapper.
install_desktop_entry() {
	if [ -e "$desktop_file" ] && ! managed_file "$desktop_file"; then
		warn "keeping $desktop_file and its icons, which the Voxmasq AppImage did not write"
		return 0
	fi
	exec_value=$(desktop_quote "$wrapper")
	VOXMASQ_DESKTOP_EXEC=$exec_value awk -v marker="$MARKER" '
		NR == 1 { print marker }
		/^TryExec=/ { next }
		/^Exec=voxmasq( |$)/ { print "Exec=" ENVIRON["VOXMASQ_DESKTOP_EXEC"] substr($0, 13); next }
		{ print }
	' "$APPDIR/$ASSETS/$APP_ID.desktop" | write_file_atomic 0644 "$desktop_file"
	if [ -d "$APPDIR/$ASSETS/icons" ]; then
		(cd "$APPDIR/$ASSETS/icons" && find . -type f) | while IFS= read -r icon; do
			write_file_atomic 0644 "$data/icons/${icon#./}" <"$APPDIR/$ASSETS/icons/$icon"
		done
	fi
	if command -v update-desktop-database >/dev/null 2>&1; then
		update-desktop-database "$data/applications" >/dev/null 2>&1 || true
	fi
}

remove_desktop_entry() {
	if managed_file "$desktop_file"; then
		rm -f "$desktop_file"
		if [ -d "$APPDIR/$ASSETS/icons" ]; then
			(cd "$APPDIR/$ASSETS/icons" && find . -type f) | while IFS= read -r icon; do
				rm -f "$data/icons/${icon#./}"
			done
		fi
		if command -v update-desktop-database >/dev/null 2>&1; then
			update-desktop-database "$data/applications" >/dev/null 2>&1 || true
		fi
	elif [ -e "$desktop_file" ]; then
		warn "keeping $desktop_file, which the Voxmasq AppImage did not write"
	fi
}

# The push-to-talk superkey and the instructions' own keys, where Voxmasq
# wrote them for another installation; those the user changed stay.
refresh_superkeys() {
	run_python_as_wrapper -m voxmasq push-to-talk refresh
}

systemd_user_available() {
	command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1
}

# What `voxmasq service status` says, as shell assignments: the unit's state,
# whether it runs the wrapper, and systemd's view of it.
service_report() {
	run_python_as_wrapper -c '
import asyncio
from voxmasq import service
unit = service.unit_path()
present = unit.exists() or unit.is_symlink()
report, _ = asyncio.run(service.status())
print("unit=" + ("missing" if not present else "managed" if report["managed"] else "foreign"))
print("unit_current=" + ("yes" if report["current"] else "no"))
print("unit_enabled=" + (report.get("enabled") or "unknown").split()[0])
print("unit_active=" + (report.get("active") or "unknown").split()[0])
'
}

# install: write the unit for the wrapper, enable it, and (re)start it.
# refresh: the same for a unit that was enabled, a restart for one that only
# ran, and nothing for a service the user turned off.
setup_service() {
	mode=$1
	[ "$mode" != skip ] || return 0
	unit=missing unit_current=no unit_enabled=unknown unit_active=unknown
	if ! systemd_user_available; then
		warn "no systemd user manager was found; start the daemon yourself with: $wrapper daemon"
		return 0
	fi
	eval "$(service_report)"
	if [ "$unit" = foreign ]; then
		warn "keeping the voxmasq.service you wrote or another package installed; it is not changed"
		return 0
	fi
	if [ "$mode" = refresh ]; then
		if [ "$unit_enabled" != enabled ]; then
			if [ "$unit_active" = active ]; then
				step "Restarting the background service"
				systemctl --user try-restart voxmasq.service || {
					warn "could not restart voxmasq.service"
					return 1
				}
			fi
			return 0
		fi
	fi
	step "Starting the background service"
	"$wrapper" service install || {
		warn "could not set up voxmasq.service; run \`voxmasq service install\` to see why"
		return 1
	}
}

# Writes everything outside the runtime from this runtime's assets. The
# installer and the updater run it from the runtime they just activated.
refresh_integration() {
	service_mode=install
	while [ "$#" -gt 0 ]; do
		case $1 in
			--service=install | --service=refresh | --service=skip) service_mode=${1#--service=} ;;
			*) usage_error "unknown option: $1" ;;
		esac
		shift
	done
	refuse_root
	resolve_paths
	[ "$(launch_mode)" = installed ] || die "--refresh-integration runs from the active runtime"
	check_wrapper_destination
	step "Installing the voxmasq command"
	write_wrapper
	case ":$PATH:" in
		*":$bin_dir:"*) ;;
		*) warn "$bin_dir is not on your PATH; add it to run voxmasq from a terminal" ;;
	esac
	step "Adding $APP_NAME to the applications menu"
	install_desktop_entry
	step "Pointing the Keymasq superkeys at voxmasq"
	failed=
	refresh_superkeys || {
		warn "could not update the Keymasq superkeys"
		failed=1
	}
	setup_service "$service_mode" || failed=1
	# Marked only once everything is written: until then, status reports
	# integration_pending and the updater reruns this for the active runtime.
	[ -z "$failed" ] || die "some steps failed; run the same command again to finish"
	basename -- "$APPDIR" >"$runtime_root/.integrated"
}

# --- Commands ----------------------------------------------------------------

install_command() {
	service_option=--service=install
	while [ "$#" -gt 0 ]; do
		case $1 in
			--no-service) service_option=--service=skip ;;
			*) usage_error "unknown install option: $1" ;;
		esac
		shift
	done
	refuse_root
	resolve_paths
	check_wrapper_destination
	launch=$(launch_mode)
	take_lock
	if [ "$launch" = appimage ]; then
		missing=$(missing_tools sha256sum)
		[ -z "$missing" ] || die "missing tools: $missing"
		step "Copying the $APP_NAME runtime"
		sha=$(sha256sum "$APPIMAGE" | awk '{print $1}')
		previous=$(current_runtime_id)
		prepare_runtime "$APPIMAGE" "$sha"
		activate_runtime "$sha"
		prune_runtimes "$sha" "$previous"
	elif [ "$launch" != installed ]; then
		die "run the AppImage itself with --install"
	fi
	"$current/bin/voxmasq" --refresh-integration "$service_option" ||
		die "$APP_NAME is copied, but setting up its command, menu entry, superkeys, or service failed"
	log "$APP_NAME $(installed_version) is installed for $(id -un). Run it with: voxmasq"
}

uninstall_command() {
	purge=0
	while [ "$#" -gt 0 ]; do
		case $1 in
			--purge) purge=1 ;;
			*) usage_error "unknown uninstall option: $1" ;;
		esac
		shift
	done
	refuse_root
	resolve_paths
	take_lock
	step "Stopping the background service"
	unit=missing unit_current=no
	if command -v systemctl >/dev/null 2>&1; then
		eval "$(service_report)"
		if [ "$unit" = managed ] && [ "$unit_current" = yes ]; then
			# Nothing is removed yet, so the wrapper stays to run this again.
			run_python_as_wrapper -m voxmasq service uninstall ||
				die "could not remove voxmasq.service, so nothing was removed; run --uninstall again"
		elif [ "$unit" != missing ]; then
			warn "keeping voxmasq.service, which runs another Voxmasq installation"
		fi
	fi
	step "Removing $APP_NAME"
	case $(wrapper_state) in
		managed) rm -f "$wrapper" ;;
		foreign) warn "keeping $wrapper, which the Voxmasq AppImage did not install" ;;
	esac
	remove_desktop_entry
	superkey=$(config_home)/keymasq/superkeys/voxmasq.toml
	if [ "$purge" = 1 ]; then
		step "Removing the Keymasq profile and superkeys Voxmasq wrote"
		run_python_as_wrapper -m voxmasq push-to-talk remove ||
			warn "could not remove the Keymasq profile and superkeys"
	fi
	rm -rf "$runtime_root"
	if [ "$purge" = 1 ]; then
		step "Removing settings, credentials, and models"
		rm -rf "$(config_home)/voxmasq" "$install_root"
		log "$APP_NAME and its settings, credentials, and models were removed"
	else
		rm -f "$lock_file"
		rmdir "$install_root" 2>/dev/null || true
		log "$APP_NAME was removed. Your settings and credentials in $(config_home)/voxmasq and your models in $install_root/models were kept; --uninstall --purge removes them too."
		if [ -f "$superkey" ]; then
			log "The Keymasq superkeys and the Voxmasq profile in $(config_home)/keymasq were kept for your Keymasq profiles."
		fi
	fi
}

download() {
	case $1 in
		file://*) cp -- "${1#file://}" "$2" ;;
		*)
			if command -v curl >/dev/null 2>&1; then
				# A stalled transfer fails instead of holding the install lock.
				curl -fsSL --retry 2 --connect-timeout 30 --speed-limit 1024 --speed-time 60 \
					-o "$2" -- "$1"
			elif command -v wget >/dev/null 2>&1; then
				wget -q --timeout=60 --tries=3 -O "$2" -- "$1"
			else
				die "curl or wget is required for updates"
			fi
			;;
	esac
}

signing_key() {
	grep -q 'BEGIN PGP PUBLIC KEY BLOCK' "$APPDIR/$ASSETS/update-signing-key.asc" 2>/dev/null &&
		printf '%s\n' "$APPDIR/$ASSETS/update-signing-key.asc"
}

verify_signature() {
	manifest=$1
	signature=$2
	public_key=$(signing_key) ||
		die "this build of $APP_NAME has no update signing key, so it cannot check updates; download new releases from https://github.com/nyrda/voxmasq/releases"
	command -v gpg >/dev/null 2>&1 || die "gpg is required to check updates"
	gpg_home=$(mktemp -d)
	gpg_status=0
	gpg --homedir "$gpg_home" --batch --no-tty --quiet --import "$public_key" >/dev/null 2>&1 &&
		gpg --homedir "$gpg_home" --batch --no-tty --verify "$signature" "$manifest" >/dev/null 2>&1 ||
		gpg_status=$?
	gpgconf --homedir "$gpg_home" --kill all >/dev/null 2>&1 || true
	rm -rf "$gpg_home"
	[ "$gpg_status" = 0 ] || die "the update manifest's signature does not verify"
}

# Downloads the manifest and its signature into DIR, verifies the signature
# unless allowed not to, and sets version, appimage_url, and sha256.
load_manifest() {
	manifest_dir=$1
	allow_unsigned=$2
	base=${VOXMASQ_APPIMAGE_UPDATE_BASE_URL:-$DEFAULT_UPDATE_BASE_URL}
	architecture=$(uname -m)
	manifest_name=latest-$architecture.json
	download "$base/$manifest_name" "$manifest_dir/manifest.json" || die "could not download the update manifest from $base"
	if [ "$allow_unsigned" = 1 ]; then
		# Never for the release channel, whose manifests are always signed.
		[ -n "${VOXMASQ_APPIMAGE_UPDATE_BASE_URL:-}" ] ||
			die "--allow-unsigned works only with a test channel in VOXMASQ_APPIMAGE_UPDATE_BASE_URL"
		warn "not checking the update's signature, as asked; use this only for testing"
	else
		download "$base/$manifest_name.sig" "$manifest_dir/manifest.json.sig" ||
			die "could not download the update manifest's signature from $base"
		verify_signature "$manifest_dir/manifest.json" "$manifest_dir/manifest.json.sig"
	fi
	fields=$(run_python - "$manifest_dir/manifest.json" "$architecture" <<'PY'
import json
import re
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    manifest = json.load(source)
version, url, sha256 = (manifest.get(key) for key in ("version", "appimage_url", "sha256"))
if manifest.get("architecture") != sys.argv[2]:
    sys.exit(f"the update is for {manifest.get('architecture')}, not {sys.argv[2]}")
if not isinstance(version, str) or not re.fullmatch(r"[0-9][0-9A-Za-z.+-]*", version):
    sys.exit("the update manifest has no valid version")
if not isinstance(sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", sha256):
    sys.exit("the update manifest has no valid sha256")
if not isinstance(url, str) or not re.fullmatch(r"(https?|file)://[^\s'\\]+", url):
    sys.exit("the update manifest has no valid appimage_url")
print(f"version='{version}'\nappimage_url='{url}'\nsha256='{sha256}'")
PY
	) || die "the update manifest is not valid"
	version='' appimage_url='' sha256=''
	eval "$fields"
	case $appimage_url in
		https://*) ;;
		*) [ -n "${VOXMASQ_APPIMAGE_UPDATE_BASE_URL:-}" ] || die "the update manifest's AppImage is not on https" ;;
	esac
}

# Prints 1, 0, or -1 as CANDIDATE is newer than, equal to, or older than CURRENT.
compare_versions() {
	run_python - "$1" "$2" <<'PY'
import re
import sys

def key(version):
    match = re.fullmatch(r"(\d+(?:\.\d+)*)(?:(a|b|rc)(\d+)|\.dev(\d+))?", version)
    if not match:
        sys.exit(f"cannot compare the version {version}")
    release, stage, number, dev = match.groups()
    parts = [int(part) for part in release.split(".")]
    parts += [0] * (10 - len(parts))
    if dev is not None:
        return parts, 0, int(dev)
    if stage:
        return parts, {"a": 1, "b": 2, "rc": 3}[stage], int(number)
    return parts, 4, 0

current, candidate = key(sys.argv[1]), key(sys.argv[2])
print((candidate > current) - (candidate < current))
PY
}

reference_version() {
	installed_version || running_version
}

check_update_command() {
	allow_unsigned=0
	while [ "$#" -gt 0 ]; do
		case $1 in
			--allow-unsigned) allow_unsigned=1 ;;
			*) usage_error "unknown update check option: $1" ;;
		esac
		shift
	done
	resolve_paths
	check_dir=$(mktemp -d)
	trap 'rm -rf "$check_dir"' EXIT
	trap 'exit 1' HUP INT TERM
	load_manifest "$check_dir" "$allow_unsigned"
	mine=$(reference_version)
	comparison=$(compare_versions "$mine" "$version") || die "cannot compare $mine with $version"
	available=no
	[ "$comparison" != 1 ] || available=yes
	printf 'installed_version=%s\navailable_version=%s\nupdate_available=%s\nrelease_url=%s\n' \
		"$mine" "$version" "$available" "$RELEASES_URL/tag/v$version"
}

self_update_command() {
	allow_unsigned=0
	allow_downgrade=0
	while [ "$#" -gt 0 ]; do
		case $1 in
			--allow-unsigned) allow_unsigned=1 ;;
			--allow-downgrade) allow_downgrade=1 ;;
			*) usage_error "unknown update option: $1" ;;
		esac
		shift
	done
	refuse_root
	resolve_paths
	[ -x "$current/bin/voxmasq" ] || die "$APP_NAME is not installed; run the AppImage with --install"
	missing=$(missing_tools sha256sum)
	[ -z "$missing" ] || die "missing tools: $missing"
	check_wrapper_destination
	take_lock
	update_dir=$(mktemp -d "$runtime_root/.update.XXXXXX") || die "cannot write in $runtime_root"
	trap 'rm -rf "$update_dir"' EXIT
	trap 'exit 1' HUP INT TERM
	step "Checking for updates"
	load_manifest "$update_dir" "$allow_unsigned"
	mine=$(installed_version)
	comparison=$(compare_versions "$mine" "$version") || die "cannot compare $mine with $version"
	if [ "$comparison" = 0 ] && [ "$(current_runtime_id)" = "$sha256" ]; then
		if [ "$(cat "$runtime_root/.integrated" 2>/dev/null)" != "$sha256" ]; then
			"$current/bin/voxmasq" --refresh-integration --service=refresh ||
				die "refreshing the command, menu entry, or service of $APP_NAME $version failed"
		fi
		log "$APP_NAME $version is already installed"
		return 0
	fi
	if [ "$comparison" = -1 ] && [ "$allow_downgrade" != 1 ]; then
		die "the update would go back from $mine to $version; pass --allow-downgrade to do that"
	fi
	step "Downloading $APP_NAME $version"
	download "$appimage_url" "$update_dir/Voxmasq.AppImage" || die "could not download $appimage_url"
	actual=$(sha256sum "$update_dir/Voxmasq.AppImage" | awk '{print $1}')
	[ "$actual" = "$sha256" ] || die "the downloaded AppImage does not match the update manifest's sha256"
	chmod 0700 "$update_dir/Voxmasq.AppImage"
	step "Unpacking $APP_NAME $version"
	previous=$(current_runtime_id)
	prepare_runtime "$update_dir/Voxmasq.AppImage" "$sha256"
	activate_runtime "$sha256"
	"$current/bin/voxmasq" --refresh-integration --service=refresh ||
		die "$APP_NAME $version is installed, but refreshing the command, menu entry, or service failed"
	prune_runtimes "$sha256" "$previous"
	log "$APP_NAME is updated to $version"
}

status_command() {
	[ "$#" = 0 ] || usage_error "unknown status option: $1"
	resolve_paths
	launch=$(launch_mode)
	installed=no
	[ -x "$current/bin/voxmasq" ] && installed=yes
	on_path=no
	case ":$PATH:" in *":$bin_dir:"*) on_path=yes ;; esac
	desktop=no
	managed_file "$desktop_file" && desktop=yes
	service_manager=none
	unit=missing unit_current=no unit_enabled=unknown unit_active=unknown
	if systemd_user_available; then
		service_manager=systemd
	fi
	if command -v systemctl >/dev/null 2>&1; then
		eval "$(service_report)"
	fi
	superkey=$(run_python_as_wrapper -c '
from voxmasq.keymasq import superkey_state
print(superkey_state())
')
	has_key=no
	signing_key >/dev/null && has_key=yes
	# The active runtime's wrapper, menu entry, superkeys, and service were not
	# written yet, as after an update cut off past the switch.
	pending=no
	if [ "$installed" = yes ] && [ "$(cat "$runtime_root/.integrated" 2>/dev/null)" != "$(current_runtime_id)" ]; then
		pending=yes
	fi
	update_tools=$(missing_tools gpg sha256sum flock)
	download_tool=$(missing_download_tool)
	cat <<EOF
integration_version=$INTEGRATION_VERSION
version=$(running_version)
launch=$launch
appimage=$([ "$launch" = appimage ] && printf '%s' "$APPIMAGE")
installed=$installed
installed_version=$(installed_version || true)
runtime=$([ "$installed" = yes ] && cd -P -- "$current" && pwd)
wrapper=$wrapper
wrapper_state=$(wrapper_state)
bin_dir_on_path=$on_path
command_on_path=$(command -v voxmasq 2>/dev/null || true)
desktop_entry=$desktop
service_manager=$service_manager
service=$unit
service_current=$unit_current
service_enabled=$unit_enabled
service_active=$unit_active
superkey=$superkey
integration_pending=$pending
update_signing_key=$has_key
update_url=${VOXMASQ_APPIMAGE_UPDATE_BASE_URL:-$DEFAULT_UPDATE_BASE_URL}/latest-$(uname -m).json
missing_install_tools=$(missing_tools sha256sum flock)
missing_update_tools=${update_tools}${download_tool:+${update_tools:+ }$download_tool}
architecture=$(uname -m)
EOF
}

launcher_help() {
	cat <<EOF

AppImage commands:
  (no arguments)             open the settings app
  --install [--no-service]   install for this user, or repair the installation
  --uninstall [--purge]      remove it; --purge also removes settings, credentials, and models
  --check-update             show whether a newer release is available
  --self-update              install the newest release after checking its signature
  --appimage-status          show the installation's state as key=value lines
EOF
}

# Without arguments: the settings app, which offers to install a loose
# AppImage. Without a display, a terminal says what to run instead.
open_settings() {
	if [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${DISPLAY:-}" ]; then
		log "The settings app needs a desktop session. In a terminal, run this with --install to install $APP_NAME, or with --help to see its commands."
		return 0
	fi
	# The command the settings app's desktop entry runs, as `voxmasq ARGS`.
	# shellcheck disable=SC2046
	exec_python -m voxmasq $(sed -n 1p "$APPDIR/$ASSETS/settings-command")
}

main() {
	locate_appdir
	case ${0##*/} in
		qwen-live-worker) exec_worker "$@" ;;
		voxmasq-overlay) exec_overlay "$@" ;;
		voxmasq-gui) exec_python -m voxmasq.gui "$@" ;;
	esac
	if [ "$#" = 0 ]; then
		open_settings
		return 0
	fi
	command=$1
	shift
	case $command in
		--install) install_command "$@" ;;
		--uninstall) uninstall_command "$@" ;;
		--self-update) self_update_command "$@" ;;
		--check-update) check_update_command "$@" ;;
		--appimage-status) status_command "$@" ;;
		--refresh-integration) refresh_integration "$@" ;;
		-h | --help)
			run_python -m voxmasq "$command" "$@"
			launcher_help
			;;
		*) exec_python -m voxmasq "$command" "$@" ;;
	esac
}

main "$@"
