"""config.py — every editable constant of Movie Maker lives here.

Change a number or a list here and restart the service:
    systemctl --user restart moviemaker
Nothing in this file talks to the network or the disk.
"""
import os

# ───────────── where the app lives ─────────────
HOST = "127.0.0.1"
PORT = int(os.environ.get("MOVIEMAKER_PORT") or 8097)                # a second copy for testing can use another port
ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, "static")
DATA = os.environ.get("MOVIEMAKER_DATA") or os.path.join(ROOT, "data")   # tests point this at a temp folder
PUBLIC_URL = "http://127.0.0.1:8097/"
CSRF_HEADER, CSRF_VALUE = "X-Requested-By", "moviemaker"      # every POST/PUT/DELETE must carry this header
MAX_BODY = 1_000_000                                   # bytes of JSON accepted per request

# ───────────── the Studio service (pictures, voices) ─────────────
STUDIO = "http://127.0.0.1:8899"
STUDIO_HEADER = {"X-Requested-By": "studio"}
STUDIO_OUT = os.path.expanduser(os.environ.get("STUDIO_OUTPUT_DIR") or "~/ComfyUI/output")   # finished Studio pictures land here
STUDIO_LABEL = "Movie Maker"                           # every Studio job this app submits starts with this label
STILL_TIMEOUT_S = 900                                  # give up on one picture after this long (queue may be busy)

# ───────────── local language models (through the LLM gateway) ─────────────
LLM_URL = "http://127.0.0.1:8080/v1/chat/completions"
LLM_CLIENT = "Movie Maker"                             # sent as X-Client so the LLM gateway knows who is asking
LLM = {
    "careful": {"model": "Qwen3.8-27B", "label": "Careful — Qwen3.8-27B (local)",
                "timeout_s": 900, "max_tokens": 12000, "temperature": 0.7},
    "fast": {"model": "Qwen3.6-35B-A3B-fast", "label": "Fast — Qwen3.6 (local)",
             "timeout_s": 300, "max_tokens": 8000, "temperature": 0.8},
}
OTHER_LLM = {"careful": "fast", "fast": "careful"}     # who to try when the chosen one is busy or fails

# ───────────── project choices ─────────────
TARGETS = [(30, "30 seconds"), (60, "1 minute"), (120, "2 minutes"), (180, "3 minutes"), (240, "4 minutes"),
           (300, "5 minutes")]
ASPECTS = [("9:16", "9:16 vertical (phone)"), ("16:9", "16:9 wide"), ("1:1", "1:1 square")]
GENRES = ["Drama", "Comedy", "Romance", "Thriller", "Mystery", "Noir", "Sci-fi", "Fantasy", "Action",
          "Adventure", "Slice of life", "Documentary", "Western", "Musical", "Spooky"]
MOODS = ["Warm", "Hopeful", "Playful", "Tense", "Melancholy", "Dreamy", "Gritty", "Eerie", "Epic", "Calm"]
# The language the characters SPEAK (project setting "language"). These are the 11 languages the MiniMax H3
# model card lists as stable; the name goes into the prompt as it is: <d>[Japanese] …</d> / "says in natural Japanese".
# Everything else on a card (action, sound, places) stays English. Subtitles are a separate text per line.
LANGUAGES = ["English", "Japanese", "Korean", "Chinese", "Spanish", "French", "German", "Italian", "Portuguese",
             "Arabic", "Russian"]
DEFAULT_LANGUAGE = "English"

# Engines per step. "ready": False = shown in the dropdown but labelled "added in next update".
# Phase 2 reads project["engines"][step] and flips "ready" to True when an engine is wired up.
ENGINES = {
    "script": [
        {"id": "careful", "label": LLM["careful"]["label"], "ready": True},
        {"id": "fast", "label": LLM["fast"]["label"], "ready": True},
    ],
    "stills": [
        {"id": "zimage", "label": "Z-Image (local)", "ready": True},
    ],
    # Shots engines: "module" is the file in lib/engines/ (see docs/ARCHITECTURE.md "Add a new engine").
    # "ready" here is only the label on the Story screen; the engine file itself knows if it really works.
    "shots": [
        {"id": "h3-runpod", "label": "H3 on Runpod (best, paid)", "ready": True, "module": "h3_runpod"},
        {"id": "ltx-draft", "label": "LTX-2.5 draft (local, free)", "ready": True, "module": "ltx_local"},
        {"id": "h3-fw", "label": "H3 local (overnight, free)", "ready": False, "module": "h3_local"},
    ],
    "voice": [
        {"id": "voicelab", "label": "Voice clone preview (Qwen3-TTS)", "ready": True},
    ],
}
ENGINE_DEFAULTS = {"script": "careful", "stills": "zimage", "shots": "h3-runpod", "voice": "voicelab"}

# ───────────── cost / time ESTIMATES for the Shots step (shown on the Storyboard header) ─────────────
# Rough numbers for the Storyboard header only. usd_per_s = dollars per second of finished video,
# render_s_per_s = seconds of waiting per second of finished video (None = not measured yet).
# The Shots screen does NOT use these: it uses the measured rates in data/rates.json (lib/budget.py).
SHOT_ESTIMATES = {
    "h3-runpod": {"usd_per_s": 0.03, "render_s_per_s": 20},
    "ltx-draft": {"usd_per_s": 0.0, "render_s_per_s": 45},
    "h3-fw": {"usd_per_s": 0.0, "render_s_per_s": None},
}

# ───────────── shot card vocabulary (the dropdowns on the Storyboard) ─────────────
SHOT_TYPES = ["wide", "medium", "close-up", "extreme close-up", "over-the-shoulder", "two-shot", "POV",
              "low angle", "high angle", "establishing", "insert detail"]
CAMERA_MOVES = ["static", "dolly-in", "dolly-out", "tracking", "handheld", "orbit", "pan", "tilt",
                "crane up", "slow push-in"]
LIGHTINGS = ["soft window light", "golden hour", "overcast", "bright midday sun", "blue hour", "night neon",
             "moonlight", "candlelight", "studio", "practical lamps", "firelight", "foggy dawn"]
# Suggestions for the "direct this shot" boxes on a card (free text: anything else can be typed).
TALKING_TO = ["the camera", "the person on the phone", "herself", "himself", "her own reflection", "his own reflection",
              "her mother", "her father", "her friends", "a stranger", "the shop clerk", "nobody"]
EXPRESSIONS = ["cold stare", "raised eyebrow", "tight smile", "wide-eyed outrage", "narrowed, suspicious eyes",
               "warm, relaxed smile", "tired and annoyed", "trying not to laugh", "on the edge of tears", "smug and pleased",
               "nervous, glancing around", "calm and unreadable", "delighted surprise", "jaw clenched, quietly furious"]
MIN_SHOT_S, MAX_SHOT_S, DEFAULT_SHOT_S = 4, 15, 5
WORDS_PER_SECOND = 2.4          # speaking pace used to check dialogue fits: 5 s shot = 12 words
CHARS_PER_SECOND = 6.0          # the same for text without spaces (Japanese, Chinese, Korean): 5 s shot = 30 characters
MAX_SCENES, MAX_SHOTS = 40, 120

# Z-Image picture sizes are chosen by Studio from the aspect; nothing to set here.

# ═════════════ PHASE 2: the Shots step ═════════════
# ───────────── options a project (and each shot) can set ─────────────
SHOT_STEPS = [("auto", "Automatic (recommended)"), (4, "4 steps (fast)"), (8, "8 steps (slower)")]
SHOT_REALISM = [("auto", "Automatic (recommended)"), ("on", "On"), ("off", "Off")]
SHOT_SIZES = [("768p", "768p (full quality)"), ("544p", "544p (faster)"), ("480p", "480p (cheapest test)")]
SHOT_WRITERS = [("rule", "Structured (rule-based)"), ("polish", "Structured + polish (local model)")]
SHOT_MODES = [("auto", "Automatic"), ("reference", "Reference (cast portraits keep the faces)"),
              ("first", "First frame (start from the storyboard still)"), ("text", "Text only")]
MAX_TAKES_PER_REQUEST = 4          # "Try N takes"
MAX_TAKES_PER_SHOT = 12            # delete old takes before making more
# Settings the owner can change on the Settings screen (stored in data/settings.json).
SETTINGS_DEFAULTS = {
    "monthly_budget_usd": 25.0,    # paid engines stop when this month's measured spend + the new estimate would pass it
    "no_code_limit_usd": 0.0,      # batches estimated UNDER this need no approval code (0 = always ask)
    "default_engine": "h3-runpod",
    "default_steps": "auto",       # "auto" = what tested best for the mode (config.H3[...]["auto_steps"]), or 4 / 8
    "default_realism": "auto",     # "auto" = what tested best for the mode, or "on" / "off"
    "realism_strength": 0.6,
    "default_size": "768p",
    "default_writer": "rule",
    "queue_limit_s": 420,          # a paid job still waiting for a GPU after this long is cancelled (cold start is ~1-4 min)
}
RESERVE_USD = 1.0                  # never plan to spend the last dollar of Runpod credit
SHOT_TIMEOUT_S = 1500              # give up on one shot after this long (waiting + rendering)
SHOT_RETRIES = 1                   # automatic retries, for infrastructure errors only

# ───────────── approval codes (lib/approval.py): a one-time code sent through a notification bot ─────────────
NOTIFY_TOKEN_FILE = "~/.config/moviemaker/telegram-notify.token"    # Telegram bot used for approval codes
NOTIFY_CHAT = os.environ.get("MM_NOTIFY_CHAT_ID", "")                 # Telegram chat id that receives approval codes
APPROVAL_TTL_S = 15 * 60
APPROVAL_TRIES = 3

# ───────────── Runpod (paid H3 engine) ─────────────
RUNPOD = {
    "endpoint": os.environ.get("RUNPOD_ENDPOINT_ID", ""),     # serverless endpoint id (see the runpod-h3-worker repo)
    "key_file": "~/.config/moviemaker/runpod.key",            # never printed, never logged
    "api": "https://api.runpod.ai/v2",                  # run / status / cancel / health
    "rest": "https://rest.runpod.io/v1",                # endpoint settings (idle timeout)
    "graphql": "https://api.runpod.io/graphql",         # balance
    "idle_normal_s": 5,                                 # the endpoint's everyday idle timeout
    "idle_batch_s": 90,                                 # during a batch: one warm worker serves shot after shot
    "volume": os.environ.get("RUNPOD_VOLUME_ID", ""),         # network volume = S3 bucket name
    "s3_endpoint": "https://s3api-%s.runpod.io" % (os.environ.get("RUNPOD_DATACENTER") or "xx-1").lower(),
    "s3_region": (os.environ.get("RUNPOD_DATACENTER") or "xx-1").upper(),
    "s3_env_file": "~/.config/moviemaker/runpod-s3.env",      # AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY
}
# Model files on the Runpod volume. Turbo LoRAs are trained for a fixed sigma shift (video / audio):
# the first-frame 768p LoRA wants 6 / 3, the reference LoRA wants the model's own 12 / 3
# (source: github.com/ModelTC/Minimax-H3-Turbo "Model specs"). 8 steps uses the same LoRA until an
# 8-step LoRA file is put on the volume - then write its name under 8 below.
H3 = {
    "text_encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
    "video_vae": "minimax_h3_video_vae_fp16.safetensors",
    "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    "realism_lora": "h3_realism_people.safetensors",
    "sampler": "res_multistep", "scheduler": "simple", "fps": 24, "default_shift": (12.0, 3.0),
    # "auto_steps" / "auto_realism": what the "Automatic" choices mean per mode - set from benchmark runs.
    # Change them here if new tests say otherwise.
    "first": {"model": "minimax_h3_fl2va_bf16.safetensors",
              "auto_steps": {"768p": 4, "544p": 4, "480p": 4}, "auto_realism": False,
              "turbo": {4: {"lora": "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors", "shift": (6.0, 3.0)},
                        8: {"lora": "minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors", "shift": (6.0, 3.0)}}},
    "reference": {"model": "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
                  "auto_steps": {"768p": 8, "544p": 4, "480p": 4}, "auto_realism": True,
                  "turbo": {4: {"lora": "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors", "shift": (12.0, 3.0)},
                            8: {"lora": "minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors", "shift": (12.0, 3.0)}}},
    "language": DEFAULT_LANGUAGE,                        # the tag inside <d>[English] …</d> when a project has no language
    "max_ref_images": 6, "max_ref_audios": 3, "voice_ref_s": 8,
    "voice_reference": True,                             # reference mode: send each speaker's voice sample (timbre only)
    "still_in_reference": False,                         # reference mode: also send the storyboard still as a composition guide
}
H3_SIZES = {"768p": {"9:16": (768, 1344), "16:9": (1344, 768), "1:1": (1024, 1024)},
            "544p": {"9:16": (544, 960), "16:9": (960, 544), "1:1": (736, 736)},
            "480p": {"9:16": (480, 864), "16:9": (864, 480), "1:1": (640, 640)}}
VOICELAB_ROOT = STUDIO_OUT   # character voice files ("voicelab/…wav") live under here

# First guesses for cost and time; lib/budget.py keeps the measured values in data/rates.json.
RATE_DEFAULTS = {
    # measured on an RTX PRO 6000 serverless worker: $3.49 an hour while a worker is on
    "h3-runpod": {"usd_per_gpu_s": 0.00097,   # dollars per second a worker is on (waiting to start + rendering)
                  "cold_extra_s": 130,        # extra seconds for the first shot of a batch (95 GB of models load)
                  "exec_s_per_video_s": 12,   # warm worker: seconds of rendering per second of 768p video at 4 steps
                  "exec:first:768p:4": 12.1, "exec:reference:768p:4": 17.8, "exec:reference:768p:8": 33.2,
                  "exec:reference:544p:4": 9.0,
                  "tail_s": 25,               # worker time after the last shot until it switches off (seen: 15-40 s)
                  "samples": 0},
    "ltx-draft": {"exec_s_per_video_s": 45, "samples": 0},
}

# ───────────── LTX-2.5 local drafts (free) - see engines_local/ltx25/README.md ─────────────
LTX = {
    "runner": os.path.join(ROOT, "engines_local", "ltx25", "ltx_runner.py"),
    "wait_quiet_s": 20 * 60,        # how long to wait for the machine to become quiet before giving up
    # sizes measured to fit: up to 5 s at the first size, longer shots only at the small one
    "sizes": {"16:9": ((896, 512), (640, 384)), "9:16": ((512, 896), (384, 640)), "1:1": ((640, 640), (480, 480))},
    "full_size_max_s": 5, "max_s": 15,
}

# ═════════════ PHASE 3: Edit + Export ═════════════
FPS = 24                           # the whole timeline counts in frames of 1/24 s (lib/rtime.py)
MIN_CLIP_S = 0.25                  # a clip can not be trimmed shorter than this
TRANSITIONS = [("cut", "Cut"), ("crossfade", "Crossfade"), ("dip", "Dip to black")]
TRANSITION_S = [0.25, 0.5, 0.75, 1.0]     # allowed lengths of a crossfade / dip
UNDO_STEPS = 30                    # how many timeline states Undo remembers
CARD_FADE_S = 0.5                  # title cards fade in and out this long
TITLE_POSITIONS = [("top", "Top"), ("center", "Centre"), ("lower", "Lower third")]
TITLE_SIZES = [("s", "Small"), ("m", "Medium"), ("l", "Large")]
# Fonts for titles and burned-in subtitles: the first file that exists is used (check with: fc-list).
FONT_FILES = ["/usr/share/fonts/google-noto/NotoSans-Bold.ttf",
              "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Bold.ttf",
              "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf"]
# Text with Japanese / Chinese / Korean characters needs a font that has them (check with: fc-list :lang=ja).
FONT_FILES_CJK = ["/usr/share/fonts/google-noto-sans-cjk-fonts/NotoSansCJK-Bold.ttc",
                  "/usr/share/fonts/google-noto-sans-cjk-fonts/NotoSansCJK-Regular.ttc",
                  "/usr/share/fonts/google-droid-sans-fonts/DroidSansFallbackFull.ttf"]

# Render presets: picture size per aspect, x264 speed + quality (crf: lower = better), audio kbit/s,
# two_pass = measure the loudness first, then correct it exactly (slower, better).
RENDER_PRESETS = {
    "proxy": {"label": "Quick preview (360p, rough)", "x264": "ultrafast", "crf": 30, "audio_k": 96, "two_pass": False,
              "sizes": {"9:16": (360, 640), "16:9": (640, 360), "1:1": (360, 360)}},
    "draft": {"label": "Draft 480p (fast)", "x264": "veryfast", "crf": 24, "audio_k": 128, "two_pass": True,
              "sizes": {"9:16": (480, 854), "16:9": (854, 480), "1:1": (480, 480)}},
    "standard": {"label": "Standard 768p (the size the clips are made in)", "x264": "medium", "crf": 19, "audio_k": 192,
                 "two_pass": True, "sizes": {"9:16": (768, 1344), "16:9": (1344, 768), "1:1": (1024, 1024)}},
    "high": {"label": "High 1080p (upscaled: bigger, not more detailed)", "x264": "slow", "crf": 18, "audio_k": 192,
             "two_pass": True, "sizes": {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}},
}
EXPORT_PRESETS = ["draft", "standard", "high"]          # the ones offered on the Export screen
LOUDNESS = {"I": -14.0, "TP": -1.5, "LRA": 11.0}        # target loudness (LUFS), true peak (dB; AAC adds up to 0.5 on top), range
# Music is turned down while somebody speaks (ffmpeg sidechaincompress): threshold = how quiet speech
# already counts, ratio = how strongly the music drops, attack / release in milliseconds.
DUCK = {"threshold": 0.02, "ratio": 6, "attack": 150, "release": 900}
FFMPEG_GRAPH_FLAG = "-/filter_complex"   # "read the filter graph from a file" (ffmpeg 7+; older: -filter_complex_script)
RENDER_NICE = 10                         # renders run at lower priority
RENDER_MIN_FREE_GB = int(os.environ.get("MOVIEMAKER_RENDER_MIN_FREE_GB") or 15)  # a render waits while less memory than this is free (env: lower it on small machines)
RENDER_WAIT_S = 600                      # ... for at most this long

# Music: a song from the Studio library or an uploaded file. Both are copied into the project.
STUDIO_MUSIC_ROOT = STUDIO_OUT           # Studio's library files live under here
STUDIO_VIDEO_DIR = os.path.join(STUDIO_OUT, "video")    # "Add to the Studio library" copies here
MUSIC_MAX_BYTES = 40 * 1024 * 1024
MUSIC_MAX_S = 20 * 60
MUSIC_FORMATS = {"mp3": "mp3", "wav": "wav", "flac": "flac", "ogg": "ogg", "mov,mp4,m4a,3gp,3g2,mj2": "m4a"}   # ffprobe format -> extension
MUSIC_PER_PROJECT = 8

# "Send to Telegram": the Telegram bot sends the movie to the user. The token is read, never shown or logged.
TELEGRAM_SHARE = {"token_file": "~/.config/moviemaker/telegram-share.token", "chat": os.environ.get("MM_SHARE_CHAT_ID", ""),
                  "max_bytes": 49 * 1024 * 1024, "api": "https://api.telegram.org"}
