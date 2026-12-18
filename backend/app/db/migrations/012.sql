CREATE TABLE launch_defaults (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    department TEXT NOT NULL,
    contact TEXT NOT NULL
);
