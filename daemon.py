#!/usr/bin/env python3
"""cradio - Claude Radio Daemon (Raspberry Pi 版)
VOICEVOX は Ubuntu 側 (192.168.40.116:50021) をリモート利用する。
"""

import os
import sys
import time
import json
import signal
import datetime
import subprocess
import threading
import requests
import xml.etree.ElementTree as ET

# ============================================================
# Config
# ============================================================
CRADIO_DIR = os.path.dirname(os.path.abspath(__file__))
PID_FILE = "/tmp/cradio.pid"
LOG_FILE = "/tmp/cradio.log"
SCHEDULE_FILE = os.path.join(CRADIO_DIR, "schedule.txt")

# VOICEVOX は Ubuntu 側で動かし、Pi からリモートアクセス
VOICEVOX_URL = os.environ.get("VOICEVOX_URL", "http://192.168.40.116:50021")
SPEAKER_ID = int(os.environ.get("VOICEVOX_SPEAKER", "3"))

BGM_SOCK = "/tmp/claude_bgm.sock"
BGM_PID_FILE = "/tmp/claude_bgm.pid"
BGM_SCRIPT = os.path.expanduser("~/cradio/scripts/bgm.sh")

# 曜日名マップ
DAY_MAP = {
    "mon": [0], "tue": [1], "wed": [2], "thu": [3],
    "fri": [4], "sat": [5], "sun": [6],
    "月": [0], "火": [1], "水": [2], "木": [3],
    "金": [4], "土": [5], "日": [6],
    "everyday": list(range(7)),
    "毎日": list(range(7)),
    "weekday": list(range(5)),
    "平日": list(range(5)),
    "weekend": [5, 6],
    "休日": [5, 6],
}

# NHK RSS - 時間帯別ジャンル
NEWS_SCHEDULE = [
    (range(5, 11),  "world",         "https://www.nhk.or.jp/rss/news/cat6.xml", "世界"),
    (range(11, 17), "entertainment", "https://www.nhk.or.jp/rss/news/cat2.xml", "エンタメ"),
    (range(17, 24), "sports",        "https://www.nhk.or.jp/rss/news/cat5.xml", "スポーツ"),
]
NEWS_URLS = {
    "world":         ("https://www.nhk.or.jp/rss/news/cat6.xml", "世界"),
    "entertainment": ("https://www.nhk.or.jp/rss/news/cat2.xml", "エンタメ"),
    "sports":        ("https://www.nhk.or.jp/rss/news/cat5.xml", "スポーツ"),
    "domestic":      ("https://www.nhk.or.jp/rss/news/cat1.xml", "国内"),
    "economy":       ("https://www.nhk.or.jp/rss/news/cat3.xml", "経済"),
    "science":       ("https://www.nhk.or.jp/rss/news/cat4.xml", "科学・文化"),
    "top":           ("https://www.nhk.or.jp/rss/news/cat0.xml", "トップ"),
}


# ============================================================
# Logging
# ============================================================
def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")
    print(line)


# ============================================================
# VOICEVOX（Ubuntu リモート）
# ============================================================
def ensure_voicevox():
    try:
        r = requests.get(f"{VOICEVOX_URL}/version", timeout=3)
        return r.status_code == 200
    except Exception:
        log(f"[TTS] VOICEVOX に接続できません: {VOICEVOX_URL}")
        return False


BGM_VOL_FILE = "/tmp/claude_bgm_volume"
_duck_lock = threading.Lock()
_original_vol: int = 80


def _set_bgm_volume_ipc(vol):
    import socket as _sock
    if not os.path.exists(BGM_SOCK):
        return
    try:
        s = _sock.socket(_sock.AF_UNIX, _sock.SOCK_STREAM)
        s.settimeout(3)
        s.connect(BGM_SOCK)
        s.sendall((json.dumps({"command": ["set_property", "volume", int(vol)]}) + "\n").encode())
        try:
            s.recv(256)
        except Exception:
            pass
        s.close()
        log(f"[duck] volume → {vol}%")
    except Exception as e:
        log(f"[duck] socket error: {e}")


def _duck(enable):
    global _original_vol
    try:
        if not _bgm_running():
            return
        with _duck_lock:
            if enable:
                try:
                    _original_vol = int(open(BGM_VOL_FILE).read().strip())
                except Exception:
                    _original_vol = 80
                _set_bgm_volume_ipc(20)
            else:
                _set_bgm_volume_ipc(_original_vol)
    except Exception as e:
        log(f"[duck] unexpected error: {e}")


def _tts_synthesize(text, wav_path, speaker=SPEAKER_ID):
    query_resp = requests.post(
        f"{VOICEVOX_URL}/audio_query",
        params={"text": text, "speaker": speaker},
        timeout=60,
    )
    query_resp.raise_for_status()
    synth_resp = requests.post(
        f"{VOICEVOX_URL}/synthesis",
        params={"speaker": speaker},
        json=query_resp.json(),
        timeout=300,
    )
    synth_resp.raise_for_status()
    with open(wav_path, "wb") as f:
        f.write(synth_resp.content)


def speak(text, speaker=SPEAKER_ID):
    if not ensure_voicevox():
        log(f"[TTS skip] {text}")
        return
    try:
        _duck(True)
        time.sleep(0.2)
        wav = "/tmp/cradio_speak.wav"
        _tts_synthesize(text, wav, speaker)
        subprocess.run(["mpv", "--no-video", "--really-quiet", wav], timeout=120)
    except Exception as e:
        log(f"TTS error: {e}")
    finally:
        _duck(False)


def speak_batch(texts, speaker=SPEAKER_ID):
    if not ensure_voicevox():
        for t in texts:
            log(f"[TTS skip] {t}")
        return
    wavs = []
    try:
        for i, text in enumerate(texts):
            wav = f"/tmp/cradio_speak_{i}.wav"
            try:
                _tts_synthesize(text, wav, speaker)
                wavs.append(wav)
            except Exception as e:
                log(f"TTS synthesis error: {e}")
        if not wavs:
            return
        _duck(True)
        time.sleep(0.2)
        for wav in wavs:
            subprocess.run(["mpv", "--no-video", "--really-quiet", wav], timeout=120)
    except Exception as e:
        log(f"TTS error: {e}")
    finally:
        _duck(False)


# ============================================================
# BGM
# ============================================================
def _bgm_running():
    if not os.path.exists(BGM_PID_FILE):
        return False
    try:
        with open(BGM_PID_FILE) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return True
    except Exception:
        return False


BGM_STARTING_UNTIL = 0


def start_bgm():
    global BGM_STARTING_UNTIL
    BGM_STARTING_UNTIL = time.time() + 30
    subprocess.Popen(
        ["bash", BGM_SCRIPT],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _bgm_starting():
    return time.time() < BGM_STARTING_UNTIL


# ============================================================
# Segments
# ============================================================
def do_time_signal():
    hour = datetime.datetime.now().hour
    text = f"{hour}時です。"
    log(f"時報: {text}")
    speak(text)


def do_weather():
    log("天気予報取得中...")
    try:
        url = "https://www.jma.go.jp/bosai/forecast/data/forecast/220000.json"
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        data = r.json()
        time_series = data[0]["timeSeries"][0]
        areas = time_series["areas"]
        area = next(
            (a for a in areas if "西部" in a["area"]["name"] or "浜松" in a["area"]["name"]),
            areas[0],
        )
        weathers = area.get("weathers", [])
        today = weathers[0].replace("　", "").strip() if weathers else "不明"
        text = f"浜松市の天気予報をお伝えします。本日の天気は{today}でしょう。"
        log(f"天気: {text}")
        speak(text)
    except Exception as e:
        log(f"天気取得エラー: {e}")
        speak("天気予報の取得に失敗しました。")


def _get_news_url(category=None):
    if category and category in NEWS_URLS:
        return NEWS_URLS[category]
    hour = datetime.datetime.now().hour
    for hours, cat, url, name in NEWS_SCHEDULE:
        if hour in hours:
            return url, name
    return NEWS_URLS["top"]


def do_news(category=None):
    log("ニュース取得中...")
    try:
        url, cat_name = _get_news_url(category)
        r = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        root = ET.fromstring(r.content)
        items = root.findall(".//item")[:3]
        news_items = []
        for item in items:
            t = item.find("title")
            d = item.find("description")
            title = t.text.strip() if t is not None and t.text else None
            desc = d.text.strip() if d is not None and d.text else None
            if title:
                news_items.append((title, desc))
        if not news_items:
            speak("ニュースを取得できませんでした。")
            return
        intro = f"NHKニュース{cat_name}です。"
        log(f"ニュース: {intro + '。'.join(t for t, _ in news_items[:2])}...")
        texts = [intro]
        for title, desc in news_items:
            texts.append(title + "。")
            if desc:
                texts.append(desc)
        texts.append("以上、ニュースをお伝えしました。")
        speak_batch(texts)
    except Exception as e:
        log(f"ニュース取得エラー: {e}")
        speak("ニュースの取得に失敗しました。")


def do_schedule_check():
    if not os.path.exists(SCHEDULE_FILE):
        return
    now = datetime.datetime.now()
    target = now + datetime.timedelta(minutes=5)
    with open(SCHEDULE_FILE) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            day_str, time_str, name = parts
            days = DAY_MAP.get(day_str.lower(), [])
            try:
                h, m = map(int, time_str.split(":"))
            except ValueError:
                continue
            if target.weekday() in days and target.hour == h and target.minute == m:
                text = f"お知らせです。あと5分で{name}が始まります。"
                log(f"スケジュール通知: {text}")
                speak(text)


def do_notify(message=None):
    text = message or "Claudeの処理が終わりました。"
    log(f"Claude通知: {text}")
    speak(text)


# ============================================================
# Daemon
# ============================================================
class RadioDaemon:
    def __init__(self):
        self.running = True
        self.last_hour = -1
        self.last_minute = -1

    def _spawn(self, fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    def run(self):
        log("=== cradio daemon 起動 ===")
        if not _bgm_running():
            log("BGM開始")
            start_bgm()
            time.sleep(3)

        while self.running:
            now = datetime.datetime.now()
            h, m = now.hour, now.minute

            if m != self.last_minute:
                self.last_minute = m
                self._spawn(do_schedule_check)
                if not _bgm_running() and not _bgm_starting():
                    log("BGMが停止していたため再起動")
                    start_bgm()

            if m == 0 and h != self.last_hour:
                self.last_hour = h
                self._spawn(do_time_signal)
                if h == 7:
                    def _weather_then_news():
                        time.sleep(5)
                        do_weather()
                    self._spawn(_weather_then_news)
                if h in (8, 12, 18):
                    def _news():
                        time.sleep(8)
                        do_news()
                    self._spawn(_news)

            time.sleep(10)

        log("=== cradio daemon 停止 ===")


# ============================================================
# Entry point
# ============================================================
def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "start"

    if cmd == "start":
        with open(PID_FILE, "w") as f:
            f.write(str(os.getpid()))
        daemon = RadioDaemon()

        def _stop(signum, frame):
            daemon.running = False

        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)
        daemon.run()

    elif cmd == "news":
        do_news(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd == "weather":
        do_weather()
    elif cmd == "time":
        do_time_signal()
    elif cmd == "schedule":
        do_schedule_check()
    elif cmd == "notify":
        msg = " ".join(sys.argv[2:]) if len(sys.argv) > 2 else None
        do_notify(msg)
    else:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
