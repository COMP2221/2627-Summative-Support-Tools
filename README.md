# RetroCore Test Kit

Run `check.sh` to see how your submission is doing before you upload it.
It is recommended you git pull when ever you test to make sure you have the latest version.

## Setup (once)

You need `bash`, `gcc`, `make` and Python 3 (Linux, macOS, or WSL on Windows). The report
preview needs one Python package:

```bash
python3 -m pip install -r requirements.txt
```

On mira you will need a virtual env for python.

```bash
python3 -m venv .env
souce .env/bin/activate

```

Put your `allocator.c` `Makefile` and report files in this folder.

## Use

```bash
bash check.sh         # basic checks, published scenarios and the report
bash check.sh tests   # only the basic checks and the published scenarios
bash check.sh report  # only the report
```

It does what the autograder does with your submission:

1. **Basic checks 1-9** (no marks): files present, `make clean && make all`, `liballocator.so`,
   `testharness`, Makefile targets, `allocator.h` matches the published interface, the harness
   builds against your library, `mm_init`, a first allocation.
2. **Published scenarios**: every `tests/*.test` run with the harness (10 second limit each).
   A failing one shows the first failing checks and how to re-run it.
3. **Your report**, rendered to `report.html` (see `README_REPORT.md`), with the page space each
   section uses out of 40 lines.

It also writes `results.html`: open it in a browser to see the same results laid out like the
Gradescope page, with your report in the first box (keep `report.html` beside it).

The marked tests are hidden until marks are released, so passing everything here is a guide,
not your mark.

## Files

You edit `allocator.c`, `Makefile`, `report_*.md` and the images they use. Do not edit `allocator.h`,
 `testharness.c` or `check.sh`. Do not submit what `check.sh` generates:
`liballocator.so`, `*.o`, `testharness`, `report.html`, `results.html` and `.check/`.
