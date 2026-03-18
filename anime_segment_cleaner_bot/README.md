# Anime Segment Cleaner Bot

A production-ready Telegram bot that automatically detects and removes inserted intros, outros, and branded clips from anime videos by comparing them with a clean reference video.

## Features

- **Multi-stage comparison**: perceptual hashing (dHash) + audio MFCC fingerprinting
- **Tolerant matching**: handles different encodes, watermarks, bitrates, loudness
- **Multiple insertion types**: extra intro, outro, mid-episode branded clips
- **MongoDB persistence**: task state survives bot restarts
- **Up to 10 simultaneous tasks** via asyncio semaphore
- **Premium UX**: progress messages, clean summaries, inline buttons

---

## Requirements

- Python 3.11+
- FFmpeg + ffprobe
- MongoDB (local or Atlas)
- Telegram API credentials

---

## Installation on Ubuntu/Debian VPS

### 1. Install system dependencies

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3.11 python3.11-venv python3-pip ffmpeg mongodb
```

> For MongoDB: see https://www.mongodb.com/docs/manual/tutorial/install-mongodb-on-ubuntu/

### 2. Clone/upload the project

```bash
# Upload the folder to your VPS, e.g.
scp -r anime_segment_cleaner_bot user@yourserver:~/
cd ~/anime_segment_cleaner_bot
```

### 3. Create a virtual environment

```bash
python3.11 -m venv venv
source venv/bin/activate
```

### 4. Install Python packages

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

> **Note:** `opencv-python-headless` is used (no GUI). If you get libGL errors, install:
> ```bash
> sudo apt install -y libglib2.0-0
> ```

### 5. Configure environment variables

```bash
cp .env.example .env
nano .env
```

Fill in:
```
API_ID=12345678
API_HASH=abcdefabcdefabcdef
BOT_TOKEN=123456:ABC-DEF...
OWNER_ID=123456789
MONGO_URI=mongodb://localhost:27017
DB_NAME=anime_cleaner_bot
TEMP_DIR=./temp
MAX_CONCURRENT_TASKS=10
```

Get your API credentials from: https://my.telegram.org/apps  
Get your BOT_TOKEN from @BotFather on Telegram.  
Get your OWNER_ID from @userinfobot on Telegram.

### 6. Start MongoDB

```bash
sudo systemctl start mongod
sudo systemctl enable mongod
```

### 7. Run the bot

```bash
python3 main.py
```

---

## Running as a systemd service (recommended for VPS)

Create `/etc/systemd/system/anime-cleaner-bot.service`:

```ini
[Unit]
Description=Anime Segment Cleaner Telegram Bot
After=network.target mongod.service

[Service]
Type=simple
User=youruser
WorkingDirectory=/home/youruser/anime_segment_cleaner_bot
ExecStart=/home/youruser/anime_segment_cleaner_bot/venv/bin/python3 main.py
Restart=always
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

Then:
```bash
sudo systemctl daemon-reload
sudo systemctl enable anime-cleaner-bot
sudo systemctl start anime-cleaner-bot
sudo journalctl -u anime-cleaner-bot -f   # view logs
```

---

## Bot Usage

1. Open your bot in Telegram and send `/start`
2. Send the **edited video** (with extra segments) as Video 1
3. Send the **clean reference video** as Video 2
4. Wait for analysis — progress messages will appear
5. Receive:
   - ✅ The cleaned video
   - 🗑 The removed segment clips (or a ZIP if multiple)
   - 📊 A detailed summary with timestamps

---

## Owner Commands

| Command | Description |
|---------|-------------|
| `/stats` | Active jobs, total jobs, total users |
| `/logs` | Recent processing failures |
| `/broadcast` | (Placeholder) Broadcast to users |

---

## Project Structure

```
anime_segment_cleaner_bot/
├── main.py                     # Entry point
├── config.py                   # Env var loading
├── db.py                       # MongoDB async wrapper
├── requirements.txt
├── .env.example
├── README.md
├── temp/                       # Downloaded videos & work files
├── logs/                       # FFmpeg + bot logs
├── bot/
│   ├── __init__.py
│   ├── handlers.py             # Telegram message handlers
│   ├── states.py               # Task state constants
│   ├── progress.py             # Progress message helpers
│   └── utils.py                # Misc utilities
└── processing/
    ├── __init__.py
    ├── ffmpeg_runner.py        # Safe async FFmpeg wrapper
    ├── fingerprint.py          # Perceptual hash fingerprinting
    ├── audio_match.py          # MFCC audio timeline matching
    ├── video_match.py          # Visual frame matching
    ├── align.py                # Timeline alignment & insertion detection
    ├── segment_detector.py     # Orchestrates all detection stages
    ├── cutter.py               # FFmpeg segment cutting
    └── concat.py               # FFmpeg segment concatenation
```

---

## Concurrency Notes

- Up to `MAX_CONCURRENT_TASKS` (default 10) analysis jobs run at once.
- Additional users are queued automatically; they receive progress updates when their turn starts.
- Each job gets its own temp directory and FFmpeg log file.
- All temp files are cleaned up after the job completes (success or failure).

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| `ffmpeg: command not found` | `sudo apt install ffmpeg` |
| `libGL.so.1: cannot open shared object` | `sudo apt install libglib2.0-0` |
| MongoDB connection refused | `sudo systemctl start mongod` |
| Bot session conflict | Delete `temp/*.session` and restart |
| Large files timing out | Increase `timeout` values in `ffmpeg_runner.py` |
| No segments detected | Try sending videos in the same format/codec |

---

## How the Detection Works

1. **Stage 1 — Visual Fingerprinting**: Frames are sampled every 2 seconds. Each frame is converted to a 64×36 grayscale image and hashed with dHash (difference hash). The sequence of hashes forms a visual fingerprint.

2. **Stage 2 — Audio Matching**: Audio is extracted as mono 11025 Hz WAV. MFCC + delta + delta² features are computed. A sliding window cross-correlation finds matching regions in the audio timeline.

3. **Stage 3 — Alignment**: Visual and audio matched regions are combined and merged. Gaps and temporal offsets are handled gracefully.

4. **Stage 4 — Segment Detection**: Unmatched regions in Video 1 (parts not present in Video 2) are identified as inserted segments. They are extracted and the remaining content is concatenated into the cleaned video.

The algorithm tolerates:
- Different encoding / bitrate / resolution
- Watermarks and logos
- Audio loudness differences
- Small timing drifts
