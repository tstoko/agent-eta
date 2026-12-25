# Read by install.sh and uninstall.sh: their arguments, and where everything goes.
# Sets prefix, launch, delete, support, app, apps and agents.

fail() {
    echo "$script: $*" >&2
    exit 1
}

prefix=
launch=yes
delete=no
while [ $# -gt 0 ]; do
    case $1 in
    --prefix)
        [ $# -ge 2 ] && [ -n "$2" ] || fail "--prefix needs a folder"
        prefix=$2
        shift 2
        ;;
    --no-launch)
        launch=no
        shift
        ;;
    --delete-data)
        [ "$script" = uninstall ] || fail "usage: install.sh [--prefix DIR] [--no-launch]"
        delete=yes
        shift
        ;;
    *) fail "unknown argument: $1" ;;
    esac
done
[ -n "${HOME:-}" ] || fail "HOME is not set"
if [ -n "$prefix" ]; then
    case $prefix in
    /*) ;;
    *) prefix="$PWD/$prefix" ;;
    esac
    launch=no # the login items have one name for the whole account
else
    prefix=$HOME
fi
prefix=${prefix%/}
support=${ETA_SUPPORT_DIR:-$prefix/Library/Application Support/Agent ETA}
support=${support%/}
apps="$prefix/Applications"
app="$apps/Agent ETA.app"
agents="$prefix/Library/LaunchAgents"

# Things are removed below these, so they must be what they seem: full paths, well below the
# root, and the support folder not somebody's whole home folder.
case $prefix in
/?*) ;;
*) fail "the folder to install below must be a full path, not the root: '$prefix'" ;;
esac
case $support in
/?*/?*) ;;
*) fail "ETA_SUPPORT_DIR must be a full path of a folder of its own: '$support'" ;;
esac
[ "$support" != "${HOME%/}" ] || fail "ETA_SUPPORT_DIR must not be your home folder"
