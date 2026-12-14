"""Command line entry point: python -m lngglobe <step> or python -m lngglobe build."""

import argparse
import importlib
import logging
import subprocess
import sys

from .config import ROOT

# (step name, module) in build order. Each module exposes run(args).
STEPS = [
    ("fetch", "lngglobe.fetch"),
    ("process", "lngglobe.process"),
    ("routes", "lngglobe.routes"),
    ("model", "lngglobe.model"),
    ("scenarios", "lngglobe.scenarios"),
    ("site", "lngglobe.export"),
]


def run_tests(args):
    code = subprocess.call([sys.executable, "-m", "pytest", "-q"], cwd=ROOT)
    if code:
        sys.exit(code)


def run_step(name, args):
    if name == "test":
        return run_tests(args)
    if name == "snapshot":
        from .fetch import make_snapshot
        return make_snapshot(args)
    module = dict(STEPS)[name]
    importlib.import_module(module).run(args)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="lngglobe")
    parser.add_argument("step", choices=[s for s, _ in STEPS] + ["test", "snapshot", "build"])
    parser.add_argument("--offline", action="store_true",
                        help="skip downloads and use data/snapshot")
    parser.add_argument("--with-ais", action="store_true",
                        help="also collect live AIS positions (needs AISSTREAM_API_KEY)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")

    if args.step == "build":
        order = [s for s, _ in STEPS if s != "site"] + ["test"]
        order += [s for s, _ in STEPS if s == "site"]
        for name in order:
            logging.getLogger("lngglobe").info("step %s", name)
            run_step(name, args)
    else:
        run_step(args.step, args)


if __name__ == "__main__":
    main()
