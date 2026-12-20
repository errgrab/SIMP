PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS users (
	id				INTEGER PRIMARY KEY, -- discord user_id

	nickname		TEXT,

	lvl				INTEGER NOT NULL DEFAULT 0,
	balance			INTEGER NOT NULL DEFAULT 0,
	reputation		INTEGER NOT NULL DEFAULT 0,

	status			TEXT NOT NULL
					DEFAULT 'active'
					CHECK (status IN ('active', 'debt', 'inactive', 'frozen'))
);

CREATE TABLE IF NOT EXISTS log_message (
	id				INTEGER PRIMARY KEY,
	user_id			INTEGER NOT NULL REFERENCES users(id),
	channel_id		INTEGER NOT NULL, -- discord channel_id
	message_id		INTEGER NOT NULL UNIQUE, -- discord message_id

	chars			INTEGER NOT NULL CHECK (chars >= 0),
	words			INTEGER NOT NULL CHECK (words >= 0),
	repeated_words	INTEGER NOT NULL DEFAULT 0 CHECK (repeated_words >= 0),
	image			BOOLEAN NOT NULL DEFAULT 0,

	created_at		INTEGER NOT NULL DEFAULT (strftime('%s', 'now'))
);

CREATE TABLE IF NOT EXISTS log_mention (
	id				INTEGER PRIMARY KEY,
	user_id			INTEGER NOT NULL REFERENCES users(id),
	channel_id		INTEGER NOT NULL, -- discord channel_id
	message_id		INTEGER NOT NULL, -- discord message_id

	target_id		INTEGER NOT NULL REFERENCES users(id),

	created_at		INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),

	UNIQUE (message_id, target_id)
);

CREATE TABLE IF NOT EXISTS log_voice (
	id				INTEGER PRIMARY KEY,
	user_id			INTEGER NOT NULL REFERENCES users(id),
	channel_id		INTEGER NOT NULL, -- discord channel_id

	joined_at		INTEGER NOT NULL DEFAULT (strftime('%s', 'now')),
	left_at 		INTEGER,
	duration		INTEGER CHECK (duration IS NULL OR duration >= 0)
);

CREATE INDEX IF NOT EXISTS messages_by_time ON log_message(created_at,user_id);
CREATE INDEX IF NOT EXISTS mentions_by_target ON log_mention(target_id,created_at);
CREATE INDEX IF NOT EXISTS voice_history ON log_voice(user_id,joined_at);
BEGIN IMMEDIATE;
UPDATE log_voice SET left_at=joined_at,duration=0 WHERE left_at IS NULL
 AND id NOT IN (SELECT max(id) FROM log_voice WHERE left_at IS NULL GROUP BY user_id);
CREATE UNIQUE INDEX IF NOT EXISTS live_voice ON log_voice(user_id) WHERE left_at IS NULL;
CREATE TABLE IF NOT EXISTS heartbeat(uid INTEGER PRIMARY KEY, seen INTEGER);
CREATE TABLE IF NOT EXISTS minutes(t INTEGER,uid INTEGER,channel INTEGER,state TEXT,PRIMARY KEY(t,uid));
CREATE TABLE IF NOT EXISTS details(mid INTEGER PRIMARY KEY,media TEXT,reply INTEGER,deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS reactions(mid INTEGER,uid INTEGER,emoji TEXT,PRIMARY KEY(mid,uid,emoji));
CREATE TABLE IF NOT EXISTS teams(uid INTEGER PRIMARY KEY,name TEXT);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,name TEXT,host INTEGER,expires INTEGER);
CREATE TABLE IF NOT EXISTS attendance(event INTEGER,uid INTEGER,t INTEGER,PRIMARY KEY(event,uid));
CREATE TABLE IF NOT EXISTS cycles(start INTEGER PRIMARY KEY,finish INTEGER,report TEXT,sent INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS ledger(start INTEGER,uid INTEGER,messages INTEGER,voice INTEGER,
 bonus INTEGER,rent INTEGER,team TEXT,PRIMARY KEY(start,uid));
CREATE TABLE IF NOT EXISTS titles(start INTEGER,title TEXT,uid INTEGER,value INTEGER,PRIMARY KEY(start,title));
CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1),minutes INTEGER CHECK(minutes BETWEEN 1 AND 525600));
CREATE TABLE IF NOT EXISTS adjustments(id INTEGER PRIMARY KEY,uid INTEGER,actor INTEGER,amount INTEGER,reason TEXT,original INTEGER UNIQUE REFERENCES adjustments(id),created INTEGER DEFAULT(unixepoch()));
PRAGMA user_version=2;
COMMIT;
