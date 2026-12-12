"""Run Example A with independent native model/controller blocks."""

import json

from enersyslab.experiments.native_pathsim import run_dynamic

if __name__ == "__main__":
    print(json.dumps(run_dynamic(), indent=2))
