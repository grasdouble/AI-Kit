import sys


sys.dont_write_bytecode = True
from ._registry import memory_language, run_cli


def main():
    print(memory_language())


if __name__ == "__main__":
    run_cli(main)
