#!/bin/sh
# The tuning run that produced BENCH_TUNING in harness/common.py. About 12 minutes on 8 cores.
cd "$(dirname "$0")/../../.."
PYTHONPATH=. uv run python scripts/tune_trackers.py --curves data/bench/tuning_20261225/curves \
 --tune 20261017T171347Z-base9090.json 20261017T171911Z-base9045.json 20261224-1834-2p-sweep-b90-before.json 20261224-1916-2p-sweep-b90-before.json 20261224-2039-2p-sweep-b90-before.json 20261225T033247Z-probe2-lamp-0-45.json 20261225T033305Z-probe2-lamp-0-30.json 20261225T033343Z-probe2-lamp-0-20.json \
 --tune-shade 20261224-2057-2p-sweep-b90-before.json --tune-fractions 0.3 0.45 0.6 0.8 \
 --tune-steps 20261225T033247Z-probe2-lamp-0-45.json,20261225T033305Z-probe2-lamp-0-30.json,20261225T033343Z-probe2-lamp-0-20.json,20261225T033247Z-probe2-lamp-0-45.json 20261224-1916-2p-sweep-b90-before.json,20261224-2039-2p-sweep-b90-before.json,20261017T171911Z-base9045.json,20261224-1916-2p-sweep-b90-before.json \
 --test 20261225-0156-2p-sweep-b90-before.json 20261225T032904Z-probe-lamp-0-35.json 20261225T033009Z-probe-lamp-0-25.json 20261225T034408Z-ref57-lamp-0-59.json 20261225T034447Z-ref57-lamp-0-35.json 20261225T034525Z-ref57-lamp-0-25.json \
 --test-shade 20261225-0156-2p-sweep-b90-before.json --test-fractions 0.35 0.55 0.7 \
 --test-steps 20261225-0156-2p-sweep-b90-before.json,20261225T032904Z-probe-lamp-0-35.json,20261225T033009Z-probe-lamp-0-25.json,20261225-0156-2p-sweep-b90-before.json 20261225T034408Z-ref57-lamp-0-59.json,20261225T034447Z-ref57-lamp-0-35.json,20261225T034525Z-ref57-lamp-0-25.json,20261225T034408Z-ref57-lamp-0-59.json \
 "$@"
