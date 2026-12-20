CREATE TABLE options (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE reminders (start INTEGER PRIMARY KEY REFERENCES cycles(start));
CREATE TABLE penalties (start INTEGER REFERENCES cycles(start), uid INTEGER,
    PRIMARY KEY(start,uid));
