#!/usr/bin/env bash
# Screenshots of every screen and state of the iOS app, taken with `xcrun simctl io <device> screenshot`
# while the ScreenshotTour UI test drives the app (demo mode, plus a local test server for errors).
#
#   bash scripts/ios_screenshots.sh OUT_DIR [DEVICE] [APPEARANCE] [TEXT_SIZE] [TESTS]
#   bash scripts/ios_screenshots.sh docs/screenshots/after "iPhone 17" dark accessibility-extra-large
#
# APPEARANCE: light or dark. TEXT_SIZE: a simctl content size such as large (the default size) or
# accessibility-extra-large. TESTS: which tour steps, default all (test1_DemoWalkthrough ... test5_LiveErrors).
# Needs Xcode (DEVELOPER_DIR is set to /Applications/Xcode.app if xcode-select points elsewhere),
# and for the live-mode states the server venv (.venv) and protocols (scripts/fetch_protocols.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${1:?output folder}
DEVICE=${2:-iPhone 17}
APPEARANCE=${3:-light}
SIZE=${4:-large}
TESTS=${5:-all}
# xcode-select may point at the Command Line Tools, which have no simctl
if [ -z "${DEVELOPER_DIR:-}" ] && [[ "$(xcode-select -p 2>/dev/null)" == *CommandLineTools* ]]; then
  export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
SUFFIX="$(echo "$DEVICE" | tr ' A-Z()' '-a-z__' | tr -d '_')-$APPEARANCE-$SIZE"
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
REQ=$(mktemp -d)
FAULT=$(mktemp)
DERIVED=${DERIVED_DATA:-$(mktemp -d)}

UDID=$(xcrun simctl list devices available -j | python3 -c "
import json, sys
name = sys.argv[1]
for rt, devs in json.load(sys.stdin)['devices'].items():
    for d in devs:
        if d['name'] == name and d['isAvailable']:
            print(d['udid']); raise SystemExit
raise SystemExit('no simulator named ' + name)" "$DEVICE")
# one simulator at a time: shut down any other booted ones
xcrun simctl list devices booted -j | python3 -c "
import json, sys
for devs in json.load(sys.stdin)['devices'].values():
    for d in devs:
        if d['udid'] != sys.argv[1]: print(d['udid'])" "$UDID" | while read -r other; do
  xcrun simctl shutdown "$other" || true
done
xcrun simctl boot "$UDID" 2>/dev/null || true
xcrun simctl bootstatus "$UDID" -b >/dev/null
xcrun simctl ui "$UDID" appearance "$APPEARANCE"
xcrun simctl ui "$UDID" content_size "$SIZE"
xcrun simctl status_bar "$UDID" override --time 9:41 --batteryState charged --batteryLevel 100 \
  --cellularBars 4 --wifiBars 3 >/dev/null 2>&1 || true

# take a screenshot whenever the test asks for one
(
  while true; do
    for r in "$REQ"/*.req; do
      [ -e "$r" ] || continue
      name=$(basename "$r" .req)
      xcrun simctl io "$UDID" screenshot --type=png "$OUT/$name--$SUFFIX.png" >/dev/null 2>&1
      rm -f "$r"
    done
    sleep 0.2
  done
) &
SHOOTER=$!

SERVER_PID=""
if [ -x .venv/bin/python ] && [ -d server/protocols/protocols ]; then
  .venv/bin/python scripts/ui_test_server.py --port 8765 --key ui-test-key --fault-file "$FAULT" &
  SERVER_PID=$!
  sleep 3
fi
cleanup() {
  kill "$SHOOTER" 2>/dev/null || true
  [ -n "$SERVER_PID" ] && kill "$SERVER_PID" 2>/dev/null || true
  rm -rf "$REQ" "$FAULT"
}
trap cleanup EXIT

ONLY=(-only-testing:AyuIntakeUITests/ScreenshotTour)
if [ "$TESTS" != all ]; then
  ONLY=()
  for t in ${TESTS//,/ }; do ONLY+=(-only-testing:"AyuIntakeUITests/ScreenshotTour/$t"); done
fi

run() {
  TEST_RUNNER_AYU_SHOT_DIR="$REQ" TEST_RUNNER_AYU_FAULT_FILE="$FAULT" \
  TEST_RUNNER_AYU_LIVE_URL="http://127.0.0.1:8765" TEST_RUNNER_AYU_LIVE_KEY="ui-test-key" "$@" \
  xcodebuild test -project ios/AyuIntake.xcodeproj -scheme AyuIntake -destination "id=$UDID" \
    -derivedDataPath "$DERIVED" "${ONLY[@]}" 2>&1 | grep -E "error:|Test Case .*(passed|failed|skipped)|TEST (SUCCEEDED|FAILED)" || true
}
run env
# the denied-microphone alert needs the permission revoked first
if [ "$TESTS" = all ] || [[ "$TESTS" == *test4* ]]; then
  xcrun simctl privacy "$UDID" revoke microphone com.chinmayksingh.ayuintake >/dev/null 2>&1 || true
  ONLY=(-only-testing:AyuIntakeUITests/ScreenshotTour/test4_MicrophoneDenied)
  run env TEST_RUNNER_AYU_MIC_DENIED=1
fi
xcrun simctl ui "$UDID" content_size large
xcrun simctl ui "$UDID" appearance light
# JPEG at 1000 px tall keeps the folder small enough for git; the text stays readable
for png in "$OUT"/*--"$SUFFIX".png; do
  [ -e "$png" ] || continue
  sips -s format jpeg -s formatOptions 75 -Z 1000 "$png" --out "${png%.png}.jpg" >/dev/null && rm -f "$png"
done
shots=("$OUT"/*--"$SUFFIX".jpg)
[ -e "${shots[0]}" ] || shots=()
echo "Screenshots in $OUT (${#shots[@]} for $SUFFIX)"
