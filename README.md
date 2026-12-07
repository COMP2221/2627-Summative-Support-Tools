# RetroCore Test Kit

Run `check.sh` to see how your submission is doing before you upload it. It is recommended you
`git pull` whenever you test, to make sure you have the latest version.

## Setup (once)

You need `bash`, `gcc`, `make` and Python 3 (Linux, macOS, or WSL on Windows). The report
preview needs two Python packages (mistune renders it, Pillow checks the images):

```bash
python3 -m pip install -r requirements.txt
```

On mira you will need a virtual environment for Python:

```bash
python3 -m venv .env
source .env/bin/activate
python3 -m pip install -r requirements.txt
```

This folder also needs your `allocator.c`, `Makefile` and report files (`report_*.md` and the
images they use), and the supplied `allocator.h` and `testharness.c` from the coursework release.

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
3. **Your report**, rendered to `report.html`, with the page space each section uses out of 40
   lines. It then shows what Gradescope will do to each image in your report (cut to 920 px
   wide, compressed, or not shown) and how full each section's output space is, each with a Low,
   Medium or Severe level. Gradescope shows a limited amount of output per section and images
   count towards it, so keep images small: crop to the drawing, use dark pen on white paper, and
   save photos as JPEG about 900 pixels wide. The numbers are an estimate; Gradescope has the
   final say. The same box is added to the top of `report.html`, which still shows your
   original, full-size images. Equations written in LaTeX between `$...$` or `$$...$$` are
   drawn in the preview and on Gradescope alike (`\frac{a}{b}`, `x_i^2`, `\sum`, `\sqrt{x}`, Greek
   letters and more); `{@eq:name}` numbers one and `[@eq:name]` refers to it. Unsupported LaTeX
   is reported as an `ERROR` naming the command. The supplied `README_REPORT.md` lists everything.

It also writes `results.html`: open it in a browser to see the same results laid out like the
Gradescope page, with your report in the first box (keep `report.html` beside it).

The marked tests are hidden until marks are released, so passing everything here is a guide,
not your mark.

## Files

You edit `allocator.c`, `Makefile`, `report_*.md` and the images they use. Do not edit
`allocator.h`, `testharness.c`, `check.sh` or `report_images.py`. Do not submit what `check.sh`
generates: `liballocator.so`, `*.o`, `testharness`, `report.html`, `results.html` and `.check/`.
