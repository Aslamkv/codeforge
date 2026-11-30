import argparse
import sys
from pathlib import Path

from huggingface_hub import snapshot_download


def download(repo: str) -> Path:
    return Path(snapshot_download(repo_id=repo))


def main(argv: list[str]) -> None:
    arguments = parser().parse_args(argv)
    print(download(arguments.repo))


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python3 -m experiments.lora_threshold.models")
    commands = root.add_subparsers(dest="command", required=True)
    get = commands.add_parser("get", help="download a Hugging Face repo into the local cache")
    get.add_argument("repo")
    return root


if __name__ == "__main__":
    main(sys.argv[1:])
