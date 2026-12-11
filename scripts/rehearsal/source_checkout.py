"""Check out an exact public rehearsal source without using Git credentials."""

import os
import subprocess


def checkout(work, repo, revision):
    dest = work / repo
    git_env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    git_env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_TERMINAL_PROMPT="0")
    commands = [
        ["git", "init", "--quiet", str(dest)],
        ["git", "-C", str(dest), "fetch", "--quiet", "--depth=1",
         f"https://github.com/erp4us-org/{repo}.git", revision],
        ["git", "-C", str(dest), "checkout", "--quiet", "--detach", "FETCH_HEAD"],
    ]
    for command in commands:
        subprocess.run(command, env=git_env, check=True, timeout=120)
    if subprocess.check_output(["git", "-C", dest, "rev-parse", "HEAD"], text=True).strip() != revision:
        raise RuntimeError(f"Unexpected {repo} checkout revision")
    print(f"Public {repo}: {revision}", flush=True)
    return dest
