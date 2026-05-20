#!/bin/bash
# BGM player using yt-dlp + mpv for CLI environments

BGM_PID_FILE="/tmp/claude_bgm.pid"
BGM_TITLE_FILE="/tmp/claude_bgm_title"
BGM_LOG="/tmp/claude_bgm.log"
BGM_SOCK="/tmp/claude_bgm.sock"
BGM_VOL_FILE="/tmp/claude_bgm_volume"

stop_bgm() {
    if [ -f "$BGM_PID_FILE" ]; then
        local pid
        pid=$(cat "$BGM_PID_FILE")
        if kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null
            sleep 0.3
            kill -9 "$pid" 2>/dev/null
        fi
        rm -f "$BGM_PID_FILE" "$BGM_TITLE_FILE" "$BGM_SOCK" "$BGM_VOL_FILE"
        echo "BGMを停止しました"
    else
        echo "再生中のBGMはありません"
    fi
}

status_bgm() {
    if [ -f "$BGM_PID_FILE" ]; then
        local pid
        pid=$(cat "$BGM_PID_FILE")
        if kill -0 "$pid" 2>/dev/null; then
            local title vol
            title=$(cat "$BGM_TITLE_FILE" 2>/dev/null || echo "不明")
            vol=$(cat "$BGM_VOL_FILE" 2>/dev/null || echo "100")
            echo "再生中: $title [PID: $pid] [音量: ${vol}%]"
        else
            rm -f "$BGM_PID_FILE" "$BGM_TITLE_FILE" "$BGM_SOCK" "$BGM_VOL_FILE"
            echo "再生中のBGMはありません（プロセスが終了しています）"
        fi
    else
        echo "再生中のBGMはありません"
    fi
}

# mpv IPC経由で音量を設定 (0-100)
set_volume_ipc() {
    local vol="$1"
    if [ ! -S "$BGM_SOCK" ]; then
        return 1
    fi
    python3 - "$BGM_SOCK" "$vol" <<'EOF'
import socket, json, sys

sock_path = sys.argv[1]
volume = float(sys.argv[2])

try:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    s.connect(sock_path)
    cmd = json.dumps({"command": ["set_property", "volume", volume]}) + "\n"
    s.sendall(cmd.encode())
    s.close()
except Exception as e:
    sys.exit(1)
EOF
}

volume_bgm() {
    local raw="$1"
    # 数値部分を抽出 (例: "10%" → "10", "50" → "50")
    local vol
    vol=$(echo "$raw" | grep -oE '[0-9]+(\.[0-9]+)?')
    if [ -z "$vol" ]; then
        echo "エラー: 音量の数値を指定してください（例: 10%, 50）"
        return 1
    fi
    # 0〜100の範囲にクランプ
    vol=$(python3 -c "v=float('$vol'); print(int(min(max(v,0),100)))")

    if [ ! -f "$BGM_PID_FILE" ]; then
        echo "再生中のBGMはありません。音量 ${vol}% で新規再生します..."
        echo "$vol" > "$BGM_VOL_FILE"
        play_bgm "" "$vol"
        return
    fi

    local pid
    pid=$(cat "$BGM_PID_FILE")
    if ! kill -0 "$pid" 2>/dev/null; then
        echo "再生中のBGMはありません（プロセスが終了しています）"
        rm -f "$BGM_PID_FILE" "$BGM_TITLE_FILE" "$BGM_SOCK" "$BGM_VOL_FILE"
        return 1
    fi

    if set_volume_ipc "$vol"; then
        echo "$vol" > "$BGM_VOL_FILE"
        local title
        title=$(cat "$BGM_TITLE_FILE" 2>/dev/null || echo "不明")
        echo "音量を ${vol}% に設定しました（再生中: $title）"
    else
        echo "エラー: 音量の設定に失敗しました（IPC接続不可）"
        return 1
    fi
}

find_claude_fm() {
    echo "Claude FM ライブストリームを検索中..." >&2
    local result
    result=$(yt-dlp --match-filter "is_live" --get-title --get-id "ytsearch10:claude fm" 2>/dev/null | head -2)
    local title video_id
    title=$(echo "$result" | sed -n '1p')
    video_id=$(echo "$result" | sed -n '2p')
    if [ -z "$video_id" ]; then
        echo "エラー: Claude FM のライブ配信が見つかりませんでした" >&2
        exit 1
    fi
    echo "$title" > "$BGM_TITLE_FILE"
    echo "https://www.youtube.com/watch?v=$video_id"
}

play_bgm() {
    local query="$1"
    local initial_vol="${2:-100}"

    # 既存のBGMを停止
    if [ -f "$BGM_PID_FILE" ]; then
        local old_pid
        old_pid=$(cat "$BGM_PID_FILE")
        kill "$old_pid" 2>/dev/null
        rm -f "$BGM_PID_FILE" "$BGM_TITLE_FILE" "$BGM_SOCK" "$BGM_VOL_FILE"
        sleep 0.3
    fi

    local play_url title
    if [ -z "$query" ]; then
        play_url=$(find_claude_fm)
        [ $? -ne 0 ] && exit 1
        title=$(cat "$BGM_TITLE_FILE" 2>/dev/null)
    elif echo "$query" | grep -qE '^https?://'; then
        play_url="$query"
        echo "タイトル取得中..."
        title=$(yt-dlp --get-title --no-playlist "$query" 2>/dev/null | head -1)
        title="${title:-$query}"
    else
        echo "「$query」を検索中..."
        title=$(yt-dlp --get-title --no-playlist "ytsearch1:$query" 2>/dev/null | head -1)
        play_url=$(yt-dlp -g --no-playlist -f "bestaudio/best" "ytsearch1:$query" 2>/dev/null | head -1)
    fi

    if [ -z "$play_url" ]; then
        echo "エラー: 動画/ストリームが見つかりませんでした"
        exit 1
    fi

    echo "$title" > "$BGM_TITLE_FILE"
    echo "$initial_vol" > "$BGM_VOL_FILE"

    # mpvでバックグラウンド再生（IPC socketを有効化）
    mpv --no-video --really-quiet \
        --volume="$initial_vol" \
        --input-ipc-server="$BGM_SOCK" \
        "$play_url" > "$BGM_LOG" 2>&1 &
    local pid=$!
    echo "$pid" > "$BGM_PID_FILE"

    sleep 1.5
    if kill -0 "$pid" 2>/dev/null; then
        echo "BGM開始: $title 🎵 [音量: ${initial_vol}%]"
        echo "停止: /bgm stop  |  音量: /bgm 50%  |  状態確認: /bgm status"
    else
        echo "エラー: 再生に失敗しました"
        cat "$BGM_LOG" 2>/dev/null | tail -5
        rm -f "$BGM_PID_FILE" "$BGM_TITLE_FILE" "$BGM_SOCK" "$BGM_VOL_FILE"
        exit 1
    fi
}

# 引数が音量指定パターン（例: "10%", "50%", "volume 30", "vol 30"）か判定
is_volume_arg() {
    local arg="$*"
    echo "$arg" | grep -qE '^[0-9]+(\.[0-9]+)?%$' && return 0
    echo "$arg" | grep -qiE '^(volume|vol|音量)[[:space:]]+[0-9]+' && return 0
    return 1
}

case "$1" in
    stop|停止)
        stop_bgm ;;
    status|状態)
        status_bgm ;;
    volume|vol|音量)
        volume_bgm "$2" ;;
    *)
        if is_volume_arg "$*"; then
            # "10%" や "vol 50" のような音量指定
            volume_bgm "$*"
        else
            play_bgm "$*"
        fi
        ;;
esac
