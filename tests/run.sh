#!/bin/sh
# 全部の確認を、順に動かす。どれかが失敗したら、失敗で終わる。
#   sh tests/run.sh
# Worker の確認（watcher/test.mjs）は、rss.py の出力先を PUBLIC_DIR に渡したときだけ動かす:
#   PUBLIC_DIR=<rss.py の出力先> sh tests/run.sh
cd "$(dirname "$0")/.." || exit 1
rc=0
for t in tests/test_*.py; do
  if out=$(python3 "$t" 2>&1); then
    echo "ok   $t: $(echo "$out" | tail -1)"
  else
    echo "失敗 $t"; echo "$out" | grep "^NG" | head -5; rc=1
  fi
done
if [ -n "$PUBLIC_DIR" ]; then
  if out=$(NODE_USE_ENV_PROXY=1 node watcher/test.mjs 2>&1); then
    echo "ok   watcher/test.mjs"
  else
    echo "失敗 watcher/test.mjs"; echo "$out" | grep -i "^NG\|error" | head -5; rc=1
  fi
fi
exit $rc
