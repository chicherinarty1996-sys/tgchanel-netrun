PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    requests_day TEXT,
    requests_used INTEGER NOT NULL DEFAULT 0,
    unlocked_until TEXT,
    ref_sponsor_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_users_ref ON users(ref_sponsor_id);

CREATE TABLE IF NOT EXISTS channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id TEXT NOT NULL UNIQUE,
    username TEXT,
    title TEXT,
    type TEXT NOT NULL CHECK(type IN ('own', 'sponsor')),
    status TEXT NOT NULL DEFAULT 'active',
    bot_is_admin INTEGER NOT NULL DEFAULT 0,
    invite_link TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sponsors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel_id INTEGER NOT NULL REFERENCES channels(id),
    owner_id INTEGER,
    budget_rub REAL NOT NULL DEFAULT 0,
    cap INTEGER NOT NULL DEFAULT 100,
    delivered INTEGER NOT NULL DEFAULT 0,
    price_per_unlock REAL NOT NULL DEFAULT 30,
    creative TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'active', 'paused', 'done')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    sponsor_id INTEGER,
    type TEXT NOT NULL,
    payload TEXT,
    ts TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_events_user_type ON events(user_id, type);
CREATE INDEX IF NOT EXISTS idx_events_sponsor_type ON events(sponsor_id, type);

CREATE TABLE IF NOT EXISTS published_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_url TEXT UNIQUE,
    content_hash TEXT UNIQUE,
    draft_message_id INTEGER,
    target_message_id INTEGER,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS ref_clicks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    ref_type TEXT NOT NULL,
    ts TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ref_clicks_user ON ref_clicks(user_id, ref_type);
