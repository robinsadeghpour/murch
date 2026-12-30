"""What murch, guard and trends must agree on. Loaded by path, never from the project being read."""

import os
import re

# Files whose contents are never read: dotfiles, keys, and secret-like names or folders.
SECRET = re.compile(r"(^|/)(\.?(secrets?|credentials?)|\.env[^/]*)/"
                    r"|(^|/)(\.[^/]+|id_[a-z0-9]+|[^/]*(secret|credential|password)[^/]*)$", re.I)

SETTINGS = (("core.fsmonitor", "false"), ("core.hooksPath", os.devnull), ("core.quotePath", "false"),
            ("log.showSignature", "false"))


def git_command(*args, settings=()):
    """(command, environment) for reading the repository around the current folder.

    Inherited GIT_* variables could select another project. Fetches, prompts, hooks, fsmonitor and
    signature programs are off. Filters and diff drivers are not: a caller that reads work tree
    content through Git must switch those off itself.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # Git before 2.45 ignores GIT_NO_LAZY_FETCH, so no transport is allowed either.
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="none",
               GIT_TERMINAL_PROMPT="0", GIT_LITERAL_PATHSPECS="1")
    options = [part for key, value in (*SETTINGS, *settings) for part in ("-c", f"{key}={value}")]
    return ["git", *options, *args], env
