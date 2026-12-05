#!/usr/bin/env bash
# check.sh - a mini version of the autograder that you can run yourself.
#
#   ./check.sh           basic checks, published scenarios and your report
#   ./check.sh tests     only the basic checks and the published scenarios
#   ./check.sh report    only the report
#
# The output follows the layout of the Gradescope page, in the same order:
#   1. Basic checks 1-9 (zero marks): does it build, does a first allocation work,
#   2. the published scenarios in tests/, run with the published harness (pass or fail only),
#   3. your report, as it will be marked.
#
# It also writes results.html: open it in a browser to see the results laid out like the
# Gradescope page (coloured boxes, with your report at the top).
#
# The commands are the autograder's: `make clean` then `make all`, the supplied testharness.c
# compiled against your liballocator.so, and every scenario run with a 10 second limit.
# The marked tests are hidden and only run on Gradescope, so passing everything here is a
# guide, not your mark. The report needs: python3 -m pip install -r requirements.txt
# (mistune renders it, Pillow checks the images; without Pillow the image check is skipped)

cd "$(dirname "$0")" || exit 1
CC="${CC:-gcc}"

# Linux and macOS call it python3; Windows (Git Bash, WSL-less installs) usually python.
# Use the first one that really runs, unless PYTHON is set.
if [ -z "${PYTHON:-}" ]; then
    for candidate in python3 python; do
        if "$candidate" -c "pass" > /dev/null 2>&1; then PYTHON="$candidate"; break; fi
    done
fi
PYTHON="${PYTHON:-python3}"
TIME_LIMIT=10        # seconds per scenario, as on the autograder
FAILURES=0           # number of things that went wrong; decides the exit status
mkdir -p .check

# macOS has no `timeout` command by default; without one we fall back to a CPU-time limit.
TIMEOUT_CMD=""
command -v timeout  >/dev/null 2>&1 && TIMEOUT_CMD="timeout"
command -v gtimeout >/dev/null 2>&1 && TIMEOUT_CMD="${TIMEOUT_CMD:-gtimeout}"

heading() { printf '\n== %s ==\n' "$1"; }

# Print stdin indented to line up under a result line.
indent() { sed 's/^/         /'; }

# Print the last 25 lines of a log (the autograder shows the last lines of a failed build).
log_tail() { tail -n 25 "$1"; }

# ---------------------------------------------------------------------------
# results.html. Every result is also added to a page laid out like Gradescope's
# results: one box per result, green when it passed and red when it did not.
# The report goes in the first box, then the basic checks and scenarios.
# ---------------------------------------------------------------------------
REPORT_HTML=.check/report_box.html
CHECKS_HTML=.check/check_boxes.html
: > "$REPORT_HTML"
: > "$CHECKS_HTML"

# esc: make stdin safe to put in HTML.
esc() { sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g'; }

# item <PASS|FAIL|"NOT RUN"> <number> <title> <body> [report]: add one box.
# The number is shown before the title as on Gradescope ("0.01) Basic check 1: ...").
# Passing "report" as the fifth argument puts the box first and shows report.html in it.
item() {
    local class="failed" file="$CHECKS_HTML" heading="$3"
    [ "$1" = "PASS" ] && class="passed"
    [ -n "$2" ] && heading="$2) $3"
    [ -n "${5:-}" ] && file="$REPORT_HTML"
    {
        printf '<li class="testCase testCase-%s"><div class="testCase--header"><a>' "$class"
        printf '%s' "$heading" | esc
        printf '</a></div><div class="testCase--body"><pre>'
        printf '%s' "$4" | esc
        printf '</pre>'
        if [ -n "${5:-}" ]; then
            [ -f .check/image_warnings.html ] && cat .check/image_warnings.html
            printf '<iframe src="report.html" title="Your report"></iframe>'
        fi
        printf '</div></li>\n'
    } >> "$file"
}

# write_results_page <top text>: the page, using Gradescope's class names and colours.
write_results_page() {
    {
        cat <<'EOF'
<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Autograder Results</title>
<style>
body { margin: 0; color: #191919; font: 400 14px/20px "Noto Sans", "Open Sans", arial, sans-serif; }
.content { max-width: 1100px; margin: 0 auto; padding: 24px; }
h2 { margin: 0 0 24px; font: 600 16px/24px "Noto Sans", "Open Sans", arial, sans-serif; }
ol { list-style: none; margin: 0; padding: 0; }
pre { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere;
      font: 400 14px/20px "Noto Sans Mono", courier, monospace; }
pre:empty { display: none; }
.topLevelOutput { margin: 10px 0; padding: 12px; border: 1px solid #cdcdcd; background: #f9f9f9; }
.testCase { margin: 10px 0; border: 1px solid #cdcdcd; }
.testCase--header { padding: 12px; background: #f9f9f9; font: 600 16px/24px "Noto Sans", arial, sans-serif; }
.testCase-failed .testCase--header { color: #d40b2c; }
.testCase-passed .testCase--header { color: #007d08; }
.testCase--body { padding: 8px 12px; border-top: 1px solid #cdcdcd; }
iframe { width: 100%; height: 42rem; border: 0; }
</style></head><body><div class="content"><h2>Autograder Results</h2><ol>
EOF
        printf '<li class="topLevelOutput"><pre>%s</pre></li>\n' "$(printf '%s' "$1" | esc)"
        cat "$REPORT_HTML" "$CHECKS_HTML"
        echo "</ol></div></body></html>"
    } > results.html
}

# ---------------------------------------------------------------------------
# Running the harness
# ---------------------------------------------------------------------------

# run_harness <scenario>: runs it, leaves the exit status in $RC and the output in
# .check/harness.out / .check/harness.err. The subshell keeps the CPU limit away from this
# script, and the outer 2>/dev/null hides the shell's own "Segmentation fault" message
# (we report the status ourselves).
run_harness() {
    ( ulimit -t $((TIME_LIMIT + 2)) 2>/dev/null
      LD_LIBRARY_PATH="$PWD" DYLD_LIBRARY_PATH="$PWD" \
      $TIMEOUT_CMD ${TIMEOUT_CMD:+$TIME_LIMIT} ./.check/testharness "$1" \
          > .check/harness.out 2> .check/harness.err ) 2>/dev/null
    RC=$?
}

# harness_passed: true if the last run finished with every check passing.
harness_passed() { [ $RC -eq 0 ] && grep -q '^SUMMARY: .* 0 failed' .check/harness.out; }

# why_it_failed: one sentence about the last run, using its exit status (nothing if the
# harness ran to the end and some of its checks failed).
# 124 is `timeout`; 152 is the CPU limit (SIGXCPU) when there is no `timeout`.
why_it_failed() {
    if [ $RC -eq 124 ] || [ $RC -eq 152 ]; then
        echo "This test did not finish within $TIME_LIMIT seconds and was stopped."
    elif [ $RC -gt 128 ]; then
        echo "Your allocator crashed (signal $((RC - 128)); 11 is a segmentation fault)."
    elif [ $RC -ne 1 ]; then
        echo "The test could not run to completion (exit status $RC)."
    fi
}

# The first few failing checks of the last run.
failed_checks() { grep '^FAIL ' .check/harness.err | head -n 3; }

# ---------------------------------------------------------------------------
# Basic checks. Each result line takes the next title from these lists, so a
# check that cannot run is shown as NOT RUN rather than left out.
# ---------------------------------------------------------------------------
TITLES=(
    "Required files are present"
    "The library compiles"
    "liballocator.so is created"
    "The testharness executable is created"
    "The Makefile targets work"
    "allocator.h matches the published interface"
    "The official test harness builds against your library"
    "mm_init works"
    "A basic allocation works"
)
WHATS=(
    "allocator.c, allocator.h and Makefile are at the top level of your submission."
    "make clean && make all finishes without an error."
    "make all produces liballocator.so."
    "make all produces the testharness executable."
    "make testharness, make clean and a make test target all exist and run."
    "Your header declares mm_init, mm_malloc, mm_read, mm_write and mm_free as published."
    "The published testharness.c compiles and links with your allocator.h and liballocator.so."
    "mm_init succeeds on a fresh 4096-byte heap and returns 0."
    "mm_malloc(128) returns a block that is inside the heap and 40-byte aligned."
)
NEXT=0               # index of the next basic check to report
PASSED=0

# result <PASS|FAIL|"NOT RUN"> [detail]: report the next basic check. For NOT RUN the detail
# is the reason ("a required file is missing"); for FAIL it says what went wrong.
result() {
    local i=$NEXT body
    NEXT=$((NEXT + 1))
    printf '%-8s %s\n' "$1" "${TITLES[$i]}"
    body="What this checks: ${WHATS[$i]}

Result: "
    if [ "$1" = "PASS" ]; then
        PASSED=$((PASSED + 1))
        body="${body}passed"
    elif [ "$1" = "FAIL" ]; then
        FAILURES=$((FAILURES + 1))
        printf 'What this checks: %s\n' "${WHATS[$i]}" | indent
        [ -n "$2" ] && printf 'Result: %s\n' "$2" | indent
        body="${body}FAILED

$2"
    else
        body="${body}not run

Not run because $2."
    fi
    item "$1" "$(printf '0.%02d' "$NEXT")" "Basic check $NEXT: ${TITLES[$i]}" "$body"
}

# skip_rest <reason>: report every remaining basic check as NOT RUN.
skip_rest() { while [ $NEXT -lt ${#TITLES[@]} ]; do result "NOT RUN" "$1"; done; }

# makefile_targets: check 5, run in a copy so the real build is left alone.
makefile_targets() {
    local problems=""
    rm -rf .check/targets
    mkdir .check/targets
    for file in *; do [ -f "$file" ] && cp "$file" .check/targets/; done
    (cd .check/targets && make testharness > /dev/null 2>&1) || problems="make testharness failed."
    (cd .check/targets && make clean > /dev/null 2>&1) || problems="$problems make clean failed."
    (cd .check/targets && make -n test > /dev/null 2>&1) || problems="$problems there is no make test target."
    [ -z "$problems" ] && result PASS || result FAIL "$problems"
}

# Sets HARNESS_READY=1 when the harness was built and the public tests can run.
basic_checks() {
    HARNESS_READY=0
    local missing="" file

    for file in allocator.c allocator.h Makefile; do
        [ -f "$file" ] || missing="$missing $file"
    done
    if [ -n "$missing" ]; then
        result FAIL "Required file(s) missing from this folder:$missing."
        skip_rest "a required file is missing"
        return
    fi
    result PASS

    # The autograder removes stale outputs, then runs exactly these two commands.
    rm -f liballocator.so ./*.o
    make clean > .check/build.log 2>&1
    if make all >> .check/build.log 2>&1; then
        result PASS
        [ -f liballocator.so ] && result PASS || result FAIL "'make all' did not create liballocator.so."
        [ -f testharness ] && result PASS || result FAIL "'make all' did not create testharness."
        makefile_targets
    else
        result FAIL "'make all' failed; the last lines of its output:
$(log_tail .check/build.log)"
        result "NOT RUN" "the library did not compile"
        result "NOT RUN" "the library did not compile"
        result "NOT RUN" "the library did not compile"
    fi

    # Declaring the published prototypes after allocator.h makes the compiler complain if any
    # mm_* declaration in allocator.h differs from them.
    cat > .check/header.c <<'EOF'
#include "allocator.h"
#include <stddef.h>
#include <stdint.h>
int mm_init(uint8_t *heap, size_t heap_size);
void *mm_malloc(size_t size);
size_t mm_read(void *ptr, size_t offset, void *buf, size_t len);
size_t mm_write(void *ptr, size_t offset, const void *src, size_t len);
void mm_free(void *ptr);
void *mm_realloc(void *ptr, size_t new_size);
EOF
    if $CC -std=c11 -fsyntax-only -I. .check/header.c > .check/header.log 2>&1; then
        result PASS
    else
        result FAIL "$(log_tail .check/header.log)"
        skip_rest "allocator.h does not match the published interface"
        return
    fi

    if [ ! -f liballocator.so ]; then
        skip_rest "liballocator.so was not built"
        return
    fi

    # Compile the harness ourselves, like the autograder (which ignores your testharness).
    if $CC -std=c11 -Wall -Wextra -Wpedantic -I. testharness.c ./liballocator.so \
            -Wl,-rpath,"$PWD" -o .check/testharness > .check/harness_build.log 2>&1; then
        result PASS
    else
        result FAIL "$(log_tail .check/harness_build.log)"
        skip_rest "the test harness did not build"
        return
    fi
    HARNESS_READY=1

    # Basic checks 8 and 9 are tiny scenarios made of public harness commands.
    run_harness tests/basic_init.test
    harness_passed && result PASS || result FAIL "$(why_it_failed; failed_checks)"
    run_harness tests/basic_malloc.test
    harness_passed && result PASS || result FAIL "$(why_it_failed; failed_checks)"
}

# ---------------------------------------------------------------------------
# Published scenarios. These are the files in tests/, which the published harness runs.
# The marked tests are hidden from students until marks are released, so only the
# outcome of each scenario is shown here, with no marks and no marking feedback.
# ---------------------------------------------------------------------------
run_public_tests() {
    local scenario name detail total=0 passed=0
    for scenario in tests/*.test; do
        case "$scenario" in tests/basic_*) continue ;; esac     # used by basic checks 8 and 9
        name="$(basename "$scenario" .test)"
        total=$((total + 1))
        run_harness "$scenario"
        if harness_passed; then
            passed=$((passed + 1))
            printf 'PASS     %s\n' "$name"
            item PASS "" "Published scenario: $name" "Result: passed"
            continue
        fi

        FAILURES=$((FAILURES + 1))
        printf 'FAIL     %s\n' "$name"
        detail="$(why_it_failed
                  if [ -n "$(failed_checks)" ]; then echo "What failed:"; failed_checks | sed 's/^/  /'; fi
                  echo "Run it yourself: ./testharness $scenario")"
        printf '%s\n' "$detail" | indent
        item FAIL "" "Published scenario: $name" "Result: FAILED

$detail"
    done
    echo
    SCENARIO_LINE="$passed of $total published scenarios passed."
    echo "$SCENARIO_LINE"
}

# ---------------------------------------------------------------------------
# The report, as it will be marked: the same renderer as the autograder.
# ---------------------------------------------------------------------------
# image_warnings: what the autograder will do to the images in the report, with a Low / Medium /
# Severe level (report_images.py is the autograder's own code). Never counts as a failure.
image_warnings() {
    echo
    if "$PYTHON" -c "import PIL" 2>/dev/null; then
        "$PYTHON" report_images.py report.html .check/image_warnings.html
    else
        echo "Your images were not checked: install Pillow with"
        echo "  $PYTHON -m pip install -r requirements.txt"
    fi
    echo
}

render_report() {
    local title="Your report, as it will be marked" status
    rm -f .check/image_warnings.html
    if ! "$PYTHON" -c "import mistune" 2>/dev/null; then
        FAILURES=$((FAILURES + 1))
        echo "FAIL     The Python package mistune is not installed. Run once:"
        echo "         $PYTHON -m pip install -r requirements.txt"
        item FAIL 0 "$title" "The Python package mistune is not installed. Run once:
$PYTHON -m pip install -r requirements.txt"
        return
    fi
    # The renderer prints one "Page space: <section>: <n> of 40 lines" line per section.
    "$PYTHON" render_report.py --output report.html > .check/report.out 2> .check/report.err
    status=$?
    sed -n 's/^Page space: //p' .check/report.out | awk -F': ' '{
        split($NF, a, " "); over = (a[1] > 40) ? ", " a[1] - 40 " over" : "";
        printf "  %s: %s / 40 lines%s\n", $1, a[1], over }'
    if [ $status -eq 0 ]; then
        echo "report: rendered. Open report.html in a browser to see it."
        image_warnings
        item PASS 0 "$title" "" report
    else
        FAILURES=$((FAILURES + 1))
        echo "report: problems found:"
        sed 's/^ERROR: *//' .check/report.err | indent
        item FAIL 0 "$title" "Problems found:
$(sed 's/^ERROR: *//' .check/report.err)" report
    fi
    echo "Each section may fill one page: 40 lines, counting text, tables and figures."
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
MODE="${1:-all}"
case "$MODE" in all | tests | report) ;; *) echo "usage: ./check.sh [tests|report]"; exit 2 ;; esac

echo "Mini autograder: basic checks and published scenarios only. The marked tests are hidden"
echo "and are run on Gradescope, so this is a guide, not your mark."

if [ "$MODE" != "report" ]; then
    heading "Basic checks (no marks are awarded for these)"
    basic_checks
    echo
    BASIC_LINE="$PASSED of ${#TITLES[@]} basic checks passed (no marks are awarded for these)."
    echo "$BASIC_LINE"

    heading "Published scenarios"
    if [ "$HARNESS_READY" -eq 1 ]; then
        run_public_tests
    else
        SCENARIO_LINE="The published scenarios could not be run: your submission did not build, or the test harness did not link with it."
        echo "$SCENARIO_LINE"
        item "NOT RUN" "" "Published scenarios" "Not run because your submission did not build, or the test harness did not link with it."
    fi
fi

if [ "$MODE" != "tests" ]; then
    heading "Your report, as it will be marked"
    render_report
fi

heading "Result"
if [ $FAILURES -eq 0 ]; then
    RESULT_LINE="Everything checked here is fine."
else
    RESULT_LINE="$FAILURES problem(s) found."
fi
echo "$RESULT_LINE"

# The grey box at the top of the page, like Gradescope's top-level output.
write_results_page "The basic checks (no marks) show whether your submission builds and whether the simplest operations work. The marked tests, and your marks, appear when marks are released.

This is the mini autograder: it only runs the basic checks and the published scenarios, so it is a guide, not your mark.

${BASIC_LINE:+$BASIC_LINE
}${SCENARIO_LINE:+$SCENARIO_LINE
}$RESULT_LINE"
echo "Open results.html in a browser to see these results laid out like the Gradescope page."
exit $((FAILURES > 0))
