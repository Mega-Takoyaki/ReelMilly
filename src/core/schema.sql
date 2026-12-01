-- ADR-0011: 状態管理はSQLiteを正とする

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    kind TEXT NOT NULL,
    file_path TEXT NOT NULL,
    caption TEXT,
    x_caption TEXT,
    fanvue_text TEXT,
    audience TEXT,
    price_cents INTEGER,
    fanvue_url TEXT,
    fanvue_uuid TEXT,
    x_ok INTEGER NOT NULL DEFAULT 0,
    content_rating TEXT,
    content_rating_confirmed INTEGER NOT NULL DEFAULT 0,
    nsfw_auto_rating TEXT,
    nsfw_auto_confidence REAL,
    content_description TEXT,
    fanvue_caption_draft TEXT,
    analysis_error TEXT,
    content_hash TEXT,  -- ファイルの中身のSHA-256(重複の検出用)
    pixel_hash TEXT,    -- 画像の、デコードした画素のSHA-256(保存し直しても同じ絵なら同じ値)。動画は空。NULL=未計算
    width INTEGER,   -- 画像・動画の幅と高さ(一覧の「フル」表示で、縦横比どおりの枠を先に確保する)
    height INTEGER,
    is_illustration INTEGER NOT NULL DEFAULT 0,  -- イラストの印(既定はフォト)。既定の一覧・自動投稿から除外する
    is_broken INTEGER NOT NULL DEFAULT 0,  -- 破綻画像(AI生成特有の崩れ。キメラ)。既定の一覧・投稿から除外する
    original_name TEXT,  -- 取り込み時の元のファイル名(表示・検索・ダウンロード用)。ディスク上は<ID>.<拡張子>
    wm_path TEXT,      -- 透かし入りファイルのパス(NULL=透かし無し)。元のfile_pathは変えない
    wm_text TEXT,
    wm_position TEXT,
    deleted_at TEXT,  -- ごみ箱に入れた日時(NULL=通常)。ファイルは移動せず、一覧に出さないだけ
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assets_status ON assets(status);
CREATE INDEX IF NOT EXISTS idx_assets_content_rating ON assets(content_rating);
CREATE INDEX IF NOT EXISTS idx_assets_created_at ON assets(created_at);

CREATE TABLE IF NOT EXISTS channels (
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    PRIMARY KEY (asset_id, channel)
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_tags (
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (asset_id, tag_id)
);

CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    parent_id INTEGER REFERENCES folders(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS asset_folders (
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    PRIMARY KEY (asset_id, folder_id)
);

-- CLAUDE_HANDOFF.md 6章: 同じカレンダー日に同じjobを二度走らせないためのlast_run記録
CREATE TABLE IF NOT EXISTS job_runs (
    job_name TEXT PRIMARY KEY,
    last_run_date TEXT NOT NULL  -- YYYY-MM-DD (Asia/Tokyo基準)
);

-- ADR-0015: システムプロンプト等、本体UIの設定画面から調整可能な値を保持する
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- 投稿状態(作品の準備状態assets.statusとは別の軸)。作品 x 投稿先(channel)ごとに1行。
-- 投稿先が増えても行が増えるだけで済む。行が無い=未投稿
CREATE TABLE IF NOT EXISTS posts (
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,       -- 'fanvue' | 'x' | ...
    status TEXT NOT NULL,        -- 'posted' | 'failed'
    url TEXT,
    external_id TEXT,
    error TEXT,
    posted_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'auto',  -- 'auto'=アプリが投稿 / 'manual'=手動で投稿して、記録だけした
    PRIMARY KEY (asset_id, channel)
);
CREATE INDEX IF NOT EXISTS idx_posts_channel_status ON posts(channel, status);

-- AI処理(sfw/nsfw判定・説明文/タグ生成)の非同期キュー。ワーカーが順に処理する
CREATE TABLE IF NOT EXISTS ai_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,      -- 'nsfw' | 'describe'
    status TEXT NOT NULL,    -- 'queued' | 'running' | 'done' | 'failed'
    error TEXT,
    params TEXT,             -- タスクの設定(JSON)。透かしの文字・位置など
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ai_tasks_status ON ai_tasks(status);
CREATE INDEX IF NOT EXISTS idx_ai_tasks_asset ON ai_tasks(asset_id, kind);

-- 通知とその履歴(画面右上のベル・設定画面の「通知・ログ」)
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,      -- 'ai' | 'watermark' | 'post' | 'duplicates' | 'storage' | 'system'
    level TEXT NOT NULL DEFAULT 'info',  -- 'info' | 'success' | 'warning' | 'error'
    title TEXT NOT NULL,
    body TEXT,
    action TEXT,             -- クリックで開くポップアップ('duplicates'など)。無ければNULL
    asset_id TEXT,           -- 関連する作品(詳細画面へのリンク)
    url TEXT,                -- 関連する外部のアドレス(投稿先のURLなど。別タブで開く)
    read_at TEXT             -- 既読にした日時。NULL=未読
);
CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications(id);
CREATE INDEX IF NOT EXISTS idx_notifications_unread ON notifications(read_at);

-- (content_hashのインデックスは、既存DBに列を足したあとで作るため、db.pyの移行で作る)

-- 「重複のまま残す」とユーザーが決めた中身のハッシュ(二度と通知しない)
CREATE TABLE IF NOT EXISTS dup_ignores (
    content_hash TEXT PRIMARY KEY
);

-- 動画の編集結果(1作品に、サブ動画として複数持てる)。元の動画は変更しない。
-- ファイルは、作品のフォルダの `edits/` に置く(filenameは、そこからの相対)
CREATE TABLE IF NOT EXISTS asset_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,       -- 'trim'(切り出し)。今後: 'caption'(テロップ)・'logo'・'mosaic'など
    params TEXT NOT NULL,     -- 編集の内容(JSON)
    summary TEXT NOT NULL,    -- 画面に出す、簡単な説明(例: トリム 0:02.0～0:05.0)
    status TEXT NOT NULL,     -- 'queued' | 'running' | 'done' | 'failed'
    error TEXT,
    filename TEXT,
    duration REAL,
    size_bytes INTEGER,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_asset_edits_asset ON asset_edits(asset_id);
CREATE INDEX IF NOT EXISTS idx_asset_edits_status ON asset_edits(status);

-- 予約投稿(Fanvue・X)。時刻になったら、reelmilly watchが投稿する
CREATE TABLE IF NOT EXISTS scheduled_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,       -- 'fanvue' | 'x'
    payload TEXT NOT NULL,       -- 投稿の依頼(JSON): 作品・バージョン・投稿文・公開範囲など
    summary TEXT NOT NULL,       -- 画面に出す説明(例: Fanvue 2件)
    asset_ids TEXT NOT NULL,     -- 対象の作品ID(JSON)。作品ごとの予約の確認用
    run_at TEXT NOT NULL,        -- 実行の予定(UTC)
    status TEXT NOT NULL,        -- 'scheduled' | 'running' | 'done' | 'failed' | 'cancelled'
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_scheduled_posts_status ON scheduled_posts(status, run_at);

-- タグの別名の対応表(別名 → 標準名)。AIが付けるタグを、保存時と定期の整理で、標準名にそろえる
CREATE TABLE IF NOT EXISTS tag_aliases (
    alias TEXT PRIMARY KEY,
    canonical TEXT NOT NULL
);
