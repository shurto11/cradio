#!/bin/bash
# cradio - Claude Radio Controller (Docker)

CONTAINER="cradio"
IMAGE="cradio"
CRADIO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

_is_running() {
    docker ps --filter "name=^${CONTAINER}$" --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER}$"
}

build_cradio() {
    echo "cradio イメージをビルド中..."
    docker build -t "$IMAGE" "$CRADIO_DIR"
}

start_cradio() {
    if _is_running; then
        echo "cradioはすでに起動中です"
        return
    fi
    docker rm -f "$CONTAINER" 2>/dev/null || true
    docker run -d \
        --name "$CONTAINER" \
        --restart unless-stopped \
        --privileged \
        -v "$CRADIO_DIR/schedule.txt:/app/schedule.txt:ro" \
        "$IMAGE"
    sleep 2
    if _is_running; then
        echo "cradio起動完了！Claude Radio が始まります"
    else
        echo "エラー: 起動に失敗しました。ログ: docker logs $CONTAINER"
    fi
}

stop_cradio() {
    if _is_running; then
        docker stop "$CONTAINER" 2>/dev/null
        docker rm "$CONTAINER" 2>/dev/null
        echo "cradioを停止しました"
    else
        docker rm -f "$CONTAINER" 2>/dev/null || true
        echo "cradioは起動していません"
    fi
}

status_cradio() {
    if _is_running; then
        echo "cradio 起動中 ($(docker ps --filter "name=^${CONTAINER}$" --format '{{.Status}}'))"
        docker exec "$CONTAINER" bash scripts/bgm.sh status 2>/dev/null || true
    else
        echo "cradioは停止しています"
    fi
}

_exec() {
    if ! _is_running; then
        echo "cradioが起動していません"
        exit 1
    fi
    docker exec "$CONTAINER" python3 /app/daemon.py "$@"
}

case "$1" in
    build)          build_cradio ;;
    stop|停止)      stop_cradio ;;
    status|状態)    status_cradio ;;
    news|ニュース)   _exec news "${@:2}" ;;
    weather|天気)   _exec weather ;;
    time|時報)      _exec time ;;
    notify)         _exec notify "${@:2}" ;;
    ""|start)       start_cradio ;;
    *)
        echo "Usage: cradio.sh [build|start|stop|status|news [genre]|weather|time|notify [msg]]"
        echo "genre: world / entertainment / sports / domestic / economy / science"
        ;;
esac
