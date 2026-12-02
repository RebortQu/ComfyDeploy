"""Commit project changes when Codex stops on an agent- branch."""
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]


def git(*args, **kwargs):
    return subprocess.run(
        ["git", *args], cwd=ROOT, stdin=subprocess.DEVNULL, **kwargs
    )


def output(*args):
    return git(*args, stdout=subprocess.PIPE, check=True).stdout


def main():
    branch = output("branch", "--show-current")
    if not branch.startswith(b"agent-"):
        return

    if not output("status", "--porcelain=v1", "--untracked-files=normal",
                  "--ignore-submodules=dirty"):
        return

    # Staging every path would also mark unresolved conflicts as resolved.
    git_dir = Path(output("rev-parse", "--absolute-git-dir").decode("utf-8").rstrip("\n\r"))
    pending = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge")
    if any((git_dir / name).exists() for name in pending) or output("ls-files", "--unmerged"):
        sys.exit("Codex auto-commit skipped: finish the pending Git operation first.")

    git("add", "--all", "--", ".", check=True)
    staged = git("diff", "--cached", "--quiet", "--ignore-submodules=dirty", "--")
    if staged.returncode == 0:
        return
    if staged.returncode != 1:
        staged.check_returncode()
    if output("branch", "--show-current") != branch:
        sys.exit("Codex auto-commit stopped: the checked-out branch changed.")

    git("commit", "--quiet", "-m", "chore: save Codex task changes", check=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"Codex auto-commit failed: git {error.cmd[1]} (exit {error.returncode}).")
