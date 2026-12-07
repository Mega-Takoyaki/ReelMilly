"""ユーザー調整可能な生成設定(ADR-0015)・watch動作設定(ADR-0020)。

初期値はこのモジュールの定数として持ち、本体UIの設定画面(`/settings`)から
`settings`テーブル(`core.db`)へ保存した値があればそちらを優先する。
APIキーなどの秘密情報はここでは扱わない(`.env`のみ、環境変数から読む)。
"""
from __future__ import annotations

import sqlite3

from core import db

DEFAULT_DESCRIPTION_SYSTEM_PROMPT = (
    "あなたは画像の内容を客観的に説明するアシスタントです。"
    "写っている人物の服装・表情・ポーズ・背景・シーンの雰囲気を、"
    "日本語の簡潔な文章で説明してください。過度な性的表現は避け、事実の描写に徹してください。"
    "続けて、画像を分類・検索する際に役立つ日本語のタグを3〜5個、カンマ区切りで挙げてください。"
    "出力は必ず次の2行の形式にしてください（他の文章は含めないでください）。\n"
    "説明: <内容説明>\n"
    "タグ: <タグ1>, <タグ2>, <タグ3>"
)

DEFAULT_CAPTION_SYSTEM_PROMPT = (
    "あなたはFanvueクリエイターの投稿文を作成するアシスタントです。"
    "与えられた画像の内容説明をもとに、ファンに向けた魅力的で自然な日本語の投稿文を1〜3文程度で作成してください。"
    "絵文字は控えめにし、内容説明にない事実を作り話しないでください。"
)

DEFAULT_X_CAPTION_SYSTEM_PROMPT = (
    "あなたはX(旧Twitter)で人気のインフルエンサーです。与えられた画像の内容説明をもとに、フォロワーに向けた"
    "魅力的で自然な日本語の投稿文を作成してください。"
    "全体で100文字以内の短い1〜2文にし、絵文字を2〜3個、ハッシュタグを最大2個まで付けてください。"
    "内容説明にない事実(持ち物・場所・出来事)は書かないでください。"
    "出力は投稿文だけにし、引用符や説明は付けないでください。"
)

DEFAULT_GENERATION_PROVIDER = "claude"
DEFAULT_GENERATION_MODEL = {
    "claude": "claude-opus-5",
    "openai": "gpt-4o",
    "local": "prithivMLmods/Qwen2-VL-2B-Abliterated-Caption-it",
}
# 設定画面のモデル選択肢(プロバイダー別)。既定値は先頭に置く
GENERATION_MODEL_CHOICES = {
    "claude": [
        "claude-opus-5",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-4-5-20251001",
    ],
    "openai": ["gpt-4o", "gpt-4o-mini", "gpt-4.1"],
    "local": [
        "prithivMLmods/Qwen2-VL-2B-Abliterated-Caption-it",
        "Minthy/ToriiGate-v0.4-2B",
    ],
}
DEFAULT_CAPTION_MODE = "auto"  # "auto" | "draft"
DEFAULT_AUTO_INGEST = False  # ADR-0020: watchループでのフォルダ自動取り込み

_KEY_DESCRIPTION_PROMPT = "description_system_prompt"
_KEY_CAPTION_PROMPT = "caption_system_prompt"
_KEY_PROVIDER = "generation_provider"
_KEY_MODEL = "generation_model"
_KEY_CAPTION_MODE = "caption_mode"
_KEY_X_CAPTION_PROMPT = "x_caption_system_prompt"
_KEY_CAPTION_PROVIDER = "caption_provider"  # 投稿文の生成に使うAI。"same"(既定)=画像内容説明と同じ
_KEY_CAPTION_MODEL = "caption_model"
CAPTION_PROVIDER_SAME = "same"
DEFAULT_CAPTION_MODEL = {"claude": "claude-haiku-4-5-20251001", "openai": "gpt-4o-mini"}  # 投稿文は短いので、小さく安いモデルを既定に
_KEY_AUTO_INGEST = "watch_auto_ingest"


def get_description_system_prompt(conn: sqlite3.Connection) -> str:
    return db.get_setting(conn, _KEY_DESCRIPTION_PROMPT) or DEFAULT_DESCRIPTION_SYSTEM_PROMPT


def get_caption_system_prompt(conn: sqlite3.Connection) -> str:
    return db.get_setting(conn, _KEY_CAPTION_PROMPT) or DEFAULT_CAPTION_SYSTEM_PROMPT


def set_caption_model(conn: sqlite3.Connection, provider: str | None, model: str | None) -> None:
    """投稿文の生成に使うAIを保存する。モデル名は、空欄(=プロバイダーの既定)にもできる。"""
    if provider in (CAPTION_PROVIDER_SAME, "claude", "openai", "local"):
        db.set_setting(conn, _KEY_CAPTION_PROVIDER, provider)
    db.set_setting(conn, _KEY_CAPTION_MODEL, (model or "").strip())


def get_x_caption_system_prompt(conn: sqlite3.Connection) -> str:
    return db.get_setting(conn, _KEY_X_CAPTION_PROMPT) or DEFAULT_X_CAPTION_SYSTEM_PROMPT


def get_caption_provider(conn: sqlite3.Connection) -> str:
    return db.get_setting(conn, _KEY_CAPTION_PROVIDER) or CAPTION_PROVIDER_SAME


def get_caption_model(conn: sqlite3.Connection) -> str:
    return db.get_setting(conn, _KEY_CAPTION_MODEL) or ""


def get_generation_provider(conn: sqlite3.Connection) -> str:
    return db.get_setting(conn, _KEY_PROVIDER) or DEFAULT_GENERATION_PROVIDER


def get_generation_model(conn: sqlite3.Connection) -> str:
    stored = db.get_setting(conn, _KEY_MODEL)
    if stored:
        return stored
    provider = get_generation_provider(conn)
    return DEFAULT_GENERATION_MODEL.get(provider, "")


def get_caption_mode(conn: sqlite3.Connection) -> str:
    return db.get_setting(conn, _KEY_CAPTION_MODE) or DEFAULT_CAPTION_MODE


# --- AI処理の負荷(一時停止・CPUスレッド数・優先度) ----------------------------------
# ワーカー(reelmilly watch)が、1件ごとに読み直すので、ワーカーを再起動しなくても、すぐ(次の1件から)反映される
_KEY_AI_PAUSED = "ai_paused"
_KEY_AI_CPU_THREADS = "ai_cpu_threads"
_KEY_AI_LOW_PRIORITY = "ai_low_priority"


def get_ai_limits(conn: sqlite3.Connection) -> dict:
    """AI処理の負荷の設定。`paused`: 一時停止中 / `cpu_threads`: 使うCPUスレッド数(0=自動・制限なし) / `low_priority`: 他のアプリを優先する(既定オン)。"""
    try:
        threads = max(int(db.get_setting(conn, _KEY_AI_CPU_THREADS) or 0), 0)
    except ValueError:
        threads = 0
    return {
        "paused": db.get_setting(conn, _KEY_AI_PAUSED) == "1",
        "cpu_threads": threads,
        "low_priority": db.get_setting(conn, _KEY_AI_LOW_PRIORITY) != "0",
    }


def set_ai_limits(conn: sqlite3.Connection, paused=None, cpu_threads=None, low_priority=None) -> dict:
    if paused is not None:
        db.set_setting(conn, _KEY_AI_PAUSED, "1" if paused else "0")
    if cpu_threads is not None:
        db.set_setting(conn, _KEY_AI_CPU_THREADS, str(min(max(int(cpu_threads), 0), 64)))
    if low_priority is not None:
        db.set_setting(conn, _KEY_AI_LOW_PRIORITY, "1" if low_priority else "0")
    return get_ai_limits(conn)


def get_auto_ingest(conn: sqlite3.Connection) -> bool:
    stored = db.get_setting(conn, _KEY_AUTO_INGEST)
    if stored is None:
        return DEFAULT_AUTO_INGEST
    return stored == "1"


def set_auto_ingest(conn: sqlite3.Connection, enabled: bool) -> None:
    db.set_setting(conn, _KEY_AUTO_INGEST, "1" if enabled else "0")


# --- 投稿スケジュール(自動投稿) ---------------------------------------------------
# 画面の設定で決める。一度でも保存されていれば、config.yamlのcadenceより、こちらを優先する。
# 「曜日(複数)+時刻+ランダム幅(上下N分)+件数」の組を、いくつでも登録できる
_KEY_POST_SCHEDULE = "post_schedule"
DEFAULT_POST_SCHEDULE = {"enabled": False, "entries": []}
MAX_POST_SCHEDULE_COUNT = 10
MAX_JITTER_MINUTES = 360
MAX_POST_MEDIA = 10  # 1つの投稿にまとめる作品の数の上限(Xは、実行時に画像4枚・動画1本までに収める)
POST_SCHEDULE_CHANNELS = {"fanvue": "Fanvue", "x": "X"}
POST_ORDERS = {"random": "ランダム", "oldest": "古い順", "newest": "新しい順"}
POST_RATING_CHOICES = {"sfw": "sfwだけ", "suggestive": "suggestiveまで含める", "explicit": "explicitまで含める"}
WEEKDAY_LABELS = ["月", "火", "水", "木", "金", "土", "日"]  # datetime.weekday()の0=月曜


def _valid_time(value) -> str | None:
    import re

    match = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or "").strip())
    if not match or int(match.group(1)) > 23 or int(match.group(2)) > 59:
        return None
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def _normalize_entry(raw: dict) -> dict | None:
    """画面・保存値の1件を、正規化する。曜日が無い・時刻が不正なものは、捨てる(None)。"""
    import uuid

    days = sorted({int(d) for d in (raw.get("days") or []) if str(d).isdigit() and 0 <= int(d) <= 6})
    time = _valid_time(raw.get("time"))
    if not days or not time:
        return None
    try:
        jitter = int(raw.get("jitter") or 0)
    except (TypeError, ValueError):
        jitter = 0
    try:
        count = int(raw.get("count") or 1)
    except (TypeError, ValueError):
        count = 1
    try:
        media = int(raw.get("media") or 1)
    except (TypeError, ValueError):
        media = 1
    # 投稿先・候補の選び方。項目が無い(これらを足す前に保存した)予定は、それまでの動き(Fanvue・古い順・すべての区分)のまま
    legacy = not raw.get("channel")
    channel = str(raw.get("channel") or "fanvue")
    order = str(raw.get("order") or ("oldest" if legacy else "random"))
    rating = str(raw.get("rating") or ("explicit" if legacy else "sfw"))
    order = order if order in POST_ORDERS else "random"
    return {
        "id": str(raw.get("id") or "").strip() or uuid.uuid4().hex[:8],
        "days": days,
        "time": time,
        "jitter": min(max(jitter, 0), MAX_JITTER_MINUTES),
        "count": min(max(count, 1), MAX_POST_SCHEDULE_COUNT),
        "media": min(max(media, 1), MAX_POST_MEDIA),
        "channel": channel if channel in POST_SCHEDULE_CHANNELS else "fanvue",
        "order": order,
        "rating": rating if rating in POST_RATING_CHOICES else "sfw",
        # 投稿済みも候補に含める(ランダムのときだけ有効)
        "include_posted": str(raw.get("include_posted")) in ("1", "True", "true") and order == "random",
    }


def get_post_schedule(conn: sqlite3.Connection) -> dict | None:
    """画面で設定された投稿スケジュール({"enabled", "entries"})。一度も保存されていなければNone(config.yamlのcadenceに従う)。"""
    import json

    stored = db.get_setting(conn, _KEY_POST_SCHEDULE)
    if stored is None:
        return None
    try:
        data = json.loads(stored)
    except ValueError:
        return {"enabled": False, "entries": []}
    entries = data.get("entries")
    if entries is None and data.get("time"):  # 旧形式(毎日1つの時刻)からの移行: 全曜日の1件にする
        entries = [{"id": "legacy", "days": list(range(7)), "time": data.get("time"), "jitter": 0, "count": data.get("count")}]
    normalized = [e for e in (_normalize_entry(r) for r in (entries or [])) if e]
    return {"enabled": bool(data.get("enabled")), "entries": normalized}


def set_post_schedule(conn: sqlite3.Connection, enabled: bool, entries: list[dict]) -> None:
    """投稿スケジュールを保存する。曜日が無い・時刻が不正な行は、捨てる。"""
    import json

    normalized = [e for e in (_normalize_entry(r) for r in entries or []) if e]
    db.set_setting(conn, _KEY_POST_SCHEDULE, json.dumps({"enabled": bool(enabled), "entries": normalized}))


def planned_time(entry: dict, day, tz):
    """その日(date)の、実際の実行予定の時刻。設定の時刻に、上下`jitter`分のランダムな幅を加える。

    ランダムは、(スケジュールのID, 日付)から決まる。同じ日は、何度調べても同じ時刻になる(再起動しても変わらない)。
    日をまたがないよう、その日の0:00〜23:59に収める。
    """
    import random
    from datetime import datetime, time as dtime, timedelta

    hour, minute = (int(x) for x in entry["time"].split(":"))
    base = datetime.combine(day, dtime(hour, minute), tzinfo=tz)
    jitter = int(entry.get("jitter") or 0)
    offset = random.Random(f"{entry['id']}:{day.isoformat()}").randint(-jitter, jitter) if jitter else 0
    planned = base + timedelta(minutes=offset)
    start = datetime.combine(day, dtime(0, 0), tzinfo=tz)
    end = datetime.combine(day, dtime(23, 59), tzinfo=tz)
    return min(max(planned, start), end)


def next_planned(entry: dict, now, tz, skip_date: str | None = None):
    """次の実行予定(`now`以降で、一番近いもの)。曜日が1つも合わなければNone。"""
    from datetime import timedelta

    for offset in range(0, 8):
        day = (now + timedelta(days=offset)).date()
        if day.weekday() not in entry["days"]:
            continue
        if skip_date and day.isoformat() == skip_date:
            continue  # その日は、実行済み
        planned = planned_time(entry, day, tz)
        if planned >= now:
            return planned
    return None


def get_all_settings(conn: sqlite3.Connection) -> dict:
    return {
        "description_system_prompt": get_description_system_prompt(conn),
        "caption_system_prompt": get_caption_system_prompt(conn),
        "generation_provider": get_generation_provider(conn),
        "generation_model": get_generation_model(conn),
        "caption_mode": get_caption_mode(conn),
        "x_caption_system_prompt": get_x_caption_system_prompt(conn),
        "caption_provider": get_caption_provider(conn),
        "caption_model": get_caption_model(conn),
        "auto_ingest": get_auto_ingest(conn),
        "translate": get_translate_settings(conn),
        "post_schedule": get_post_schedule(conn) or {"enabled": False, "entries": []},
    }


_KEY_MAP = {
    "description_system_prompt": _KEY_DESCRIPTION_PROMPT,
    "caption_system_prompt": _KEY_CAPTION_PROMPT,
    "generation_provider": _KEY_PROVIDER,
    "generation_model": _KEY_MODEL,
    "caption_mode": _KEY_CAPTION_MODE,
    "x_caption_system_prompt": _KEY_X_CAPTION_PROMPT,
    "caption_provider": _KEY_CAPTION_PROVIDER,
    "caption_model": _KEY_CAPTION_MODEL,
}


def update_settings(conn: sqlite3.Connection, **kwargs) -> None:
    for name, value in kwargs.items():
        if value is None or value == "":
            continue
        db.set_setting(conn, _KEY_MAP[name], value)


def get_model_choices(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """プロバイダー別のモデル選択肢。claude/openaiは取得済みキャッシュがあればそれを使う。"""
    import json

    choices = {provider: list(models) for provider, models in GENERATION_MODEL_CHOICES.items()}
    for provider in ("claude", "openai", "local"):
        raw = db.get_setting(conn, f"model_cache_{provider}")
        if raw:
            try:
                cached = json.loads(raw)
            except ValueError:
                continue
            if isinstance(cached, list) and cached:
                choices[provider] = [str(m) for m in cached]
    return choices


def set_model_cache(conn: sqlite3.Connection, provider: str, models: list[str]) -> None:
    import json

    db.set_setting(conn, f"model_cache_{provider}", json.dumps(models))


# --- AI処理の定期実行・タグカテゴリ -------------------------------------------

AI_SCHEDULE_KINDS = ("nsfw", "describe")
AI_KIND_LABELS = {"nsfw": "区分の自動判定", "describe": "説明文生成・タグ付与"}
DEFAULT_SCHEDULE = {"enabled": False, "time": "03:00", "scope": "all", "days": 7}


def _clean_schedule(entry: dict) -> dict | None:
    import re
    import secrets

    kind = entry.get("kind")
    if kind not in AI_SCHEDULE_KINDS:
        return None
    time = entry.get("time") or ""
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time):
        time = DEFAULT_SCHEDULE["time"]
    scope = entry.get("scope") if entry.get("scope") in ("all", "days") else "all"
    try:
        days = max(1, int(entry.get("days")))
    except (TypeError, ValueError):
        days = DEFAULT_SCHEDULE["days"]
    return {
        "id": str(entry.get("id") or secrets.token_hex(4)),
        "kind": kind,
        "enabled": bool(entry.get("enabled")),
        "time": time,
        "scope": scope,
        "days": days,
    }


def get_ai_schedules(conn: sqlite3.Connection) -> list[dict]:
    """AI処理の定期実行スケジュール(複数登録できる)。

    各要素は{"id", "kind"("nsfw"/"describe"), "enabled", "time"("HH:MM"),
    "scope"("all"=全未処理 / "days"=直近`days`日以内に登録された未処理), "days"}。
    旧形式(種別ごとに1つ)の設定が残っていれば、初回に一覧形式へ引き継ぐ。
    """
    import json

    raw = db.get_setting(conn, "schedules")
    if raw is not None:
        try:
            return [e for e in (_clean_schedule(x) for x in json.loads(raw)) if e]
        except (ValueError, TypeError, AttributeError):
            return []
    legacy = []
    for kind in AI_SCHEDULE_KINDS:
        old = db.get_setting(conn, f"schedule_{kind}")
        if old:
            try:
                legacy.append(_clean_schedule({**json.loads(old), "kind": kind, "id": f"legacy-{kind}"}))
            except ValueError:
                pass
    return [e for e in legacy if e]


def set_ai_schedules(conn: sqlite3.Connection, entries: list[dict]) -> None:
    import json

    cleaned = [e for e in (_clean_schedule(x) for x in entries) if e]
    db.set_setting(conn, "schedules", json.dumps(cleaned))


def get_tag_categories(conn: sqlite3.Connection) -> list[dict]:
    """タグ生成のカテゴリ一覧。各要素は{"name": 例"服装", "options": 例"水着, 制服"(任意の候補)}。"""
    import json

    raw = db.get_setting(conn, "tag_categories")
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        return []
    return [
        {"name": str(c.get("name", "")).strip(), "options": str(c.get("options", "")).strip()}
        for c in data
        if isinstance(c, dict) and str(c.get("name", "")).strip()
    ]


def set_tag_categories(conn: sqlite3.Connection, categories: list[dict]) -> None:
    import json

    cleaned = [
        {"name": (c.get("name") or "").strip(), "options": (c.get("options") or "").strip()}
        for c in categories
        if (c.get("name") or "").strip()
    ]
    db.set_setting(conn, "tag_categories", json.dumps(cleaned, ensure_ascii=False))


def tag_category_instructions(conn: sqlite3.Connection) -> str:
    """説明文生成のシステムプロンプトへ追記する、タグカテゴリの指示文(カテゴリ未設定なら空)。"""
    categories = get_tag_categories(conn)
    if not categories:
        return ""
    lines = []
    for c in categories:
        hint = f"（候補: {c['options']}）" if c["options"] else ""
        lines.append(f"- {c['name']}{hint}")
    return (
        "\n\n【タグのカテゴリ】次の各カテゴリについて、画像に当てはまるタグを1つずつ選び、"
        "最後の「タグ:」行に「カテゴリ名=タグ」の形式でカンマ区切りで並べてください"
        "（判断できないカテゴリは省略してよい）。\n" + "\n".join(lines)
    )


# --- 透かしの既定値(設定画面で編集。ダイアログの初期値になる) ----------------------

def get_automask_defaults(conn: sqlite3.Connection) -> dict:
    """センシティブ領域の自動検出ダイアログの既定値(部位・感度・広げ幅・動画の検査間隔・種類・強さ)。設定画面で編集する。"""
    import json

    from core import autodetect, mask

    result = {**autodetect.clean_options(None), "style": autodetect.DEFAULT_STYLE, "strength": autodetect.DEFAULT_STRENGTH}
    raw = db.get_setting(conn, "automask_defaults")
    if raw:
        try:
            saved = json.loads(raw)
            result.update(autodetect.clean_options({**result, **saved}))
            result.update(mask.clean_params([{"x": 0, "y": 0, "w": 1, "h": 1}], saved.get("style", result["style"]), saved.get("strength", result["strength"])))
            result.pop("regions", None)
        except (ValueError, TypeError, mask.MaskError):
            pass  # 壊れた保存値は、既定に戻す
    return result


def set_automask_defaults(conn: sqlite3.Connection, parts, sensitivity, padding, interval, style, strength) -> None:
    """検証に通らない値は保存せず、例外(MaskError)を送出する。"""
    import json

    from core import autodetect, mask

    options = autodetect.clean_options({"parts": list(parts or []), "sensitivity": sensitivity, "padding": padding, "interval": interval})
    base = mask.clean_params([{"x": 0, "y": 0, "w": 1, "h": 1}], style, strength)
    db.set_setting(conn, "automask_defaults", json.dumps({**options, "style": base["style"], "strength": base["strength"]}, ensure_ascii=False))


# --- 投稿文の英訳(追記/置換、英文を上/下) ----------------------------------------------

TRANSLATE_MODES = {"append": "追記する", "replace": "置き換える"}
TRANSLATE_ORDERS = {"english_first": "英文を上、原文を下に置く", "original_first": "原文を上、英文を下に置く"}


def get_translate_settings(conn: sqlite3.Connection) -> dict:
    mode = db.get_setting(conn, "translate_mode")
    order = db.get_setting(conn, "translate_order")
    return {
        "mode": mode if mode in TRANSLATE_MODES else "append",
        "order": order if order in TRANSLATE_ORDERS else "english_first",
    }


def set_translate_settings(conn: sqlite3.Connection, mode, order) -> None:
    if mode in TRANSLATE_MODES:
        db.set_setting(conn, "translate_mode", mode)
    if order in TRANSLATE_ORDERS:
        db.set_setting(conn, "translate_order", order)


def get_watermark_defaults(conn: sqlite3.Connection) -> dict:
    import json

    from core import watermark

    result = dict(watermark.DEFAULTS)
    raw = db.get_setting(conn, "watermark_defaults")
    if raw:
        try:
            saved = json.loads(raw)
        except ValueError:
            saved = {}
        if saved.get("text"):
            result["text"] = saved["text"]
        keys = watermark.normalize_positions(saved.get("positions") or saved.get("position"))
        if keys:
            result["positions"] = keys
        for name in ("opacity", "size"):
            if saved.get(name) is not None:
                result[name] = saved[name]
    return result


def set_watermark_defaults(conn: sqlite3.Connection, text, positions, opacity, size) -> None:
    """検証に通らない値は保存せず、例外(WatermarkError)を送出する。"""
    import json

    from core import watermark

    params = watermark.clean_params(text, positions, opacity, size)
    db.set_setting(conn, "watermark_defaults", json.dumps(params, ensure_ascii=False))
