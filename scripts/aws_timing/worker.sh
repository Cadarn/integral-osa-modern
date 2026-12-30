#!/bin/bash
# Runs on one EC2 machine: time one OSA build, save the results to S3, then shut down.
# launch.py fills in BUCKET, JOB, VARIANT, SIZES, REPEATS and MAX_MINUTES above this line.
set -euxo pipefail
shutdown -h +"$MAX_MINUTES"
export HOME=/root
IN="s3://$BUCKET/osa11.2-src4/input"
OUT="s3://$BUCKET/osa11.2-src4/results/$JOB"
LOG=/var/log/osa_timing.log
exec > >(tee -a "$LOG") 2>&1
finish() {
    code=$?
    set +e
    echo "exit $code" | tee /tmp/status
    [ -d /work/repo/benchmark_runs ] && aws s3 sync --only-show-errors /work/repo/benchmark_runs "$OUT/runs" \
        --exclude '*' --include '*.json' --include '*commonlog.txt' --include '*scw.list' --include '*isgri_mosa_*.fits'
    aws s3 cp --only-show-errors "$LOG" "$OUT/worker.log"
    aws s3 cp --only-show-errors /tmp/status "$OUT/status"
    shutdown -h now
}
trap finish EXIT

mkdir -p /work/data/scw/0060 /work/data/ic /work/repo
cd /work
dnf install -y -q docker tar gzip findutils
systemctl start docker
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH=/root/.local/bin:$PATH
aws configure set default.s3.max_concurrent_requests 50

# Data: reuse the calibration and raw data already in the bucket, then check every file.
aws s3 cp --only-show-errors "$IN/windows_100.list" . &
aws s3 cp --only-show-errors "$IN/manifest.md5" . &
aws s3 cp --only-show-errors "$IN/repo.tar.gz" - | tar xz -C repo &
aws s3 cp --only-show-errors "$IN/support.tar.gz" - | tar xzS -C data --no-same-owner &
aws s3 sync --only-show-errors "s3://$BUCKET/caldb/ic/ibis/" data/ic/ibis/ &
aws s3 sync --only-show-errors "s3://$BUCKET/rev0060/data/scw/0060/" data/scw/0060/ --exclude 'rev.001/*' &
if [ "$VARIANT" = x86-isdc ]; then
    docker pull -q "$ISDC_IMAGE" &
else
    aws s3 cp --only-show-errors "$IN/image-$VARIANT.tar.gz" - | gunzip | docker load &
fi
for job in $(jobs -p); do wait "$job"; done
find data/scw/0060 -path '*/rev.001' -prune -o -name '*.fits.gz' -print0 | xargs -0 -P 8 -n 20 gunzip
while read -r w; do ln -sfn ../rev.001 "data/scw/0060/$w/rev.001"; done < windows_100.list
(cd data && split -n l/8 ../manifest.md5 /tmp/part. && ls /tmp/part.* | xargs -P 8 -n 1 md5sum -c --quiet)
echo "All $(wc -l < manifest.md5) files match the checksum list"

cd repo
OUTDIR=benchmark_runs/osa11.2
mkdir -p "$OUTDIR"
aws s3 sync --only-show-errors "$OUT/runs/osa11.2" "$OUTDIR"
token=$(curl -s -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 600')
meta() { curl -s -H "X-aws-ec2-metadata-token: $token" "http://169.254.169.254/latest/meta-data/$1"; }
{ echo "$(meta instance-id) $(meta instance-type) $(meta placement/availability-zone)"; lscpu; uname -r; } | tee /tmp/machine.txt
aws s3 cp --only-show-errors /tmp/machine.txt "$OUT/machine.txt"

bench() {
    PYTHONPATH=src uv run --no-project --python 3.12 --with 'astropy,numpy,scipy,typer,rich,pydantic,httpx[http2]' \
        python scripts/run_phase_b_benchmark.py --archs "$VARIANT" --archive-dir /work/data --resume "$@"
}
# A short check first: stop here if it fails.
bench --sizes 2 --repeats 1 --output "$OUTDIR/check.json"
grep -q '"success": true' "$OUTDIR"/run_scw2_*/rep_1/result.json
aws s3 cp --only-show-errors "$OUTDIR"/run_scw2_*/rep_1/result.json "$OUT/check.json"

# Save each result as it finishes, in case the machine is reclaimed.
while sleep 120; do
    aws s3 sync --only-show-errors "$OUTDIR" "$OUT/runs/osa11.2" --exclude '*' --include '*.json'
done &
bench --sizes "$SIZES" --repeats "$REPEATS"
