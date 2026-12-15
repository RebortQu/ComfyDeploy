"""Commit changes in each repository when Codex stops on an agent- branch."""
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "cloud-deploy" / "artifacts"


class CommitStopped(RuntimeError):
    """The repository needs attention before it can be committed."""


def git(repo, *args, **kwargs):
    return subprocess.run(
        ["git", *args], cwd=repo, stdin=subprocess.DEVNULL, **kwargs
    )


def output(repo, *args):
    return git(repo, *args, stdout=subprocess.PIPE, check=True).stdout


def commit_repository(repo):
    branch = output(repo, "branch", "--show-current")
    if not branch.startswith(b"agent-"):
        return

    if not output(
        repo, "status", "--porcelain=v1", "--untracked-files=normal",
        "--ignore-submodules=dirty",
    ):
        return

    # Staging every path would also mark unresolved conflicts as resolved.
    git_dir = Path(output(repo, "rev-parse", "--absolute-git-dir").decode("utf-8").rstrip("\n\r"))
    pending = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge")
    if any((git_dir / name).exists() for name in pending) or output(repo, "ls-files", "--unmerged"):
        raise CommitStopped("finish the pending Git operation first.")

    git(repo, "add", "--all", "--", ".", check=True)
    staged = git(repo, "diff", "--cached", "--quiet", "--ignore-submodules=dirty", "--")
    if staged.returncode == 0:
        return
    if staged.returncode != 1:
        staged.check_returncode()
    if output(repo, "branch", "--show-current") != branch:
        raise CommitStopped("the checked-out branch changed.")

    git(repo, "commit", "--quiet", "-m", "chore: save Codex task changes", check=True)


def commit_project_changes():
    commit_repository(ROOT)


def commit_artifact_changes():
    if (ARTIFACTS / ".git").is_dir():
        commit_repository(ARTIFACTS)


def main():
    failed = False
    for name, commit_changes in (
        ("project", commit_project_changes),
        ("artifacts", commit_artifact_changes),
    ):
        try:
            commit_changes()
        except CommitStopped as error:
            print(f"Codex auto-commit stopped in {name}: {error}", file=sys.stderr)
            failed = True
        except subprocess.CalledProcessError as error:
            command = error.cmd[1]
            print(
                f"Codex auto-commit failed in {name}: git {command} (exit {error.returncode}).",
                file=sys.stderr,
            )
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
