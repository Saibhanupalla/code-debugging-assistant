import os
import sys
import argparse
from app.verifier import apply_patch_and_run_tests


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--patch-file", required=True)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()

    with open(args.patch_file, "r", encoding="utf-8") as f:
        patch = f.read()
    res = apply_patch_and_run_tests(patch, args.repo)
    print(res)


if __name__ == "__main__":
    main()