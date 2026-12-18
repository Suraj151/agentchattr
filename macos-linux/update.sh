#!/bin/sh
# Desktop Git installs only. Always run as the desktop user.
set -eu
cd "$(dirname "$0")/.."
if [ ! -e .git ] || ! git symbolic-ref -q HEAD >/dev/null; then
    echo "Use a Git checkout on a branch. For ZIP installs, see README.md." >&2
    exit 1
fi
# Never merge, rebase, reset, or stash local changes.
git -c merge.autoStash=false -c rebase.autoStash=false pull --no-rebase --ff-only --no-autostash
exec sh macos-linux/install_desktop.sh "$@"
