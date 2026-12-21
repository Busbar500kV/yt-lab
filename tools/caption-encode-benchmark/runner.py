"""Execute FFmpeg stages sequentially and emit one elapsed time per stage."""

import subprocess
import sys
import time


def main():
    stages = [[]]
    for argument in sys.argv[1:]:
        if argument == "--next-stage":
            stages.append([])
        else:
            stages[-1].append(argument)

    if not all(stages):
        raise ValueError("empty stage")
    for command in stages:
        start = time.perf_counter_ns()
        subprocess.run(command, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        print(time.perf_counter_ns() - start, flush=True)


if __name__ == "__main__":
    main()
