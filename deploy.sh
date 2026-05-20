#!/bin/bash
# cradio を Raspberry Pi にデプロイし Docker イメージをビルドする
set -e

RASPI="shurto11@yoshu.raspi.lan"
REMOTE_DIR="~/cradio"

echo "=== cradio を $RASPI にデプロイ中 ==="

rsync -avz --exclude='deploy.sh' \
    "$(dirname "$0")/" \
    "$RASPI:$REMOTE_DIR/"

ssh -o ConnectTimeout=10 "$RASPI" "
    set -e
    chmod +x $REMOTE_DIR/scripts/cradio.sh $REMOTE_DIR/scripts/bgm.sh $REMOTE_DIR/daemon.py
    echo '--- Docker イメージをビルド中 ---'
    docker build -t cradio $REMOTE_DIR/
    echo '--- デプロイ完了 ---'
    echo '起動: bash ~/cradio/scripts/cradio.sh start'
"
