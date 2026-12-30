#!/bin/bash
# Link every command and role agent into each local Claude Code account, so they
# are typed as /apply-quality-bar and so on, and a `git pull` here updates them
# everywhere. The working agreement (taste.md) is loaded by a SessionStart hook:
# add `cat <this repo>/taste.md` to each account's settings, or install as a plugin.
#
# For Codex and other agents that read ~/.agents/skills:
#   ./install.sh --agent         link the murch skill (portable/) and the murch command
#   ./install.sh --remove-agent  remove those two links, only if they are the ones --agent made
set -e
REPO="$(cd "$(dirname "$0")" && pwd)"

fail() { echo "error: $*" >&2; exit 1; }
links_to() { # <link> <file or folder in this checkout>; also true for a dangling link to it
    [ -L "$1" ] && { [ "$1" -ef "$2" ] || [ "$(readlink "$1")" = "$2" ]; }
}
check_link() { # <file or folder in this checkout> <link>; changes nothing
    links_to "$2" "$1" && return
    if [ -e "$2" ] || [ -L "$2" ]; then
        fail "$2 already exists and does not lead to $1. Nothing was changed."
    fi
    local DIR
    DIR="$(dirname "$2")"
    while [ ! -e "$DIR" ] && [ ! -L "$DIR" ]; do DIR="$(dirname "$DIR")"; done
    [ -d "$DIR" ] && [ -w "$DIR" ] && [ -x "$DIR" ] || fail "$DIR is not a writable folder. Nothing was changed."
}
add_link() { # <file or folder in this checkout> <link>
    if links_to "$2" "$1"; then echo "already linked: $2"; return; fi
    mkdir -p "$(dirname "$2")"
    ln -sn "$1" "$2"
    echo "linked $2"
}
remove_link() { # <file or folder in this checkout> <link>
    if [ -L "$2" ] && [ "$(readlink "$2")" = "$1" ]; then # exactly what add_link wrote
        rm "$2"
        echo "removed $2"
    elif [ -e "$2" ] || [ -L "$2" ]; then
        echo "kept $2 (not the link --agent makes to $1)"
    fi
}

if [ $# -gt 0 ]; then
    case "$#:$1" in
        1:--agent|1:--remove-agent) ;;
        *) echo "usage: ./install.sh [--agent | --remove-agent]" >&2; exit 2 ;;
    esac
    [ -n "$HOME" ] || fail "HOME is not set."
    # The real path, even when this script is reached through a link.
    REPO="$(cd -P "$(dirname "$0")" && pwd -P)"
    SKILL="$HOME/.agents/skills/murch"
    COMMAND="$HOME/.local/bin/murch"
    if [ "$1" = "--remove-agent" ]; then
        remove_link "$REPO/murch" "$COMMAND"
        remove_link "$REPO/portable" "$SKILL"
        exit 0
    fi
    [ -f "$REPO/portable/SKILL.md" ] || fail "$REPO/portable/SKILL.md is missing. Nothing was changed."
    [ -f "$REPO/murch" ] && [ -x "$REPO/murch" ] || fail "$REPO/murch is missing or not executable. Nothing was changed."
    check_link "$REPO/portable" "$SKILL"
    check_link "$REPO/murch" "$COMMAND"
    add_link "$REPO/portable" "$SKILL"
    add_link "$REPO/murch" "$COMMAND"
    case ":$PATH:" in
        *":$HOME/.local/bin:"*) ;;
        *) echo "note: $HOME/.local/bin is not on your PATH" ;;
    esac
    exit 0
fi

link_all() { # <source dir> <target dir>
    local SRC="$1" DEST="$2"
    mkdir -p "$DEST"
    for ITEM in "$SRC"/*; do
        [ -e "$ITEM" ] || continue
        NAME=$(basename "$ITEM")
        TARGET="$DEST/$NAME"
        if [ -e "$TARGET" ] && [ ! -L "$TARGET" ]; then
            echo "skip $TARGET (a real file is already there)"
            continue
        fi
        ln -sfn "$ITEM" "$TARGET"
    done
}
for CONFIG in "$HOME"/.claude "$HOME"/.claude-*; do
    [ -d "$CONFIG" ] && [ -f "$CONFIG/.claude.json" -o -f "$CONFIG/settings.json" ] || continue
    # An account whose folder is itself a link already shares another account's.
    [ -L "$CONFIG/skills" ] || link_all "$REPO/skills" "$CONFIG/skills"
    [ -L "$CONFIG/agents" ] || link_all "$REPO/agents" "$CONFIG/agents"
    echo "linked into $CONFIG"
done
