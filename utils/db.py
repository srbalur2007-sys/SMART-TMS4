import sqlite3
import os

DB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'database')
DB_PATH = os.path.join(DB_DIR, 'timetable.db')

def get_conn():
    os.makedirs(DB_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    """Create all tables if they don't exist. Called on app startup."""
    conn = get_conn()
    cursor = conn.cursor()
    
    # 1. Users table (all roles)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS USERS (
        UID          TEXT PRIMARY KEY,
        NAME         TEXT NOT NULL,
        EMAIL        TEXT UNIQUE,
        PHONE        TEXT,
        PASSWORD     TEXT NOT NULL,
        ROLE         TEXT NOT NULL,          -- 'admin', 'faculty', 'student'
        AVATAR_COLOR TEXT DEFAULT '#4F8EF7',
        CREATED_AT   TEXT DEFAULT CURRENT_TIMESTAMP,
        IS_ACTIVE    INTEGER DEFAULT 1
    );
    """)

    # 2. Sections
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS SECTIONS (
        SEC_ID      TEXT PRIMARY KEY,
        NAME        TEXT NOT NULL,
        DEPARTMENT  TEXT NOT NULL,
        SEMESTER    INTEGER NOT NULL,
        STRENGTH    INTEGER DEFAULT 0,
        CREATED_AT  TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # 3. Subjects
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS SUBJECTS (
        SUB_ID         TEXT PRIMARY KEY,
        NAME           TEXT NOT NULL,
        CODE           TEXT UNIQUE NOT NULL,
        CREDITS        INTEGER DEFAULT 3,
        TYPE           TEXT DEFAULT 'Theory',  -- 'Theory', 'Lab', 'Tutorial', 'Elective'
        DEPARTMENT     TEXT,
        HOURS_PER_WEEK INTEGER DEFAULT 3,
        CREATED_AT     TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # 4. Faculty profiles (linked to USERS)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS FACULTY (
        FID                TEXT PRIMARY KEY REFERENCES USERS(UID) ON DELETE CASCADE,
        DEPARTMENT         TEXT NOT NULL,
        DESIGNATION        TEXT DEFAULT 'Assistant Professor',
        INITIALS           TEXT NOT NULL,
        SPECIALIZATION     TEXT,
        MAX_HOURS_PER_WEEK INTEGER DEFAULT 18
    );
    """)

    # 5. Students (linked to USERS)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS STUDENTS (
        SID        TEXT PRIMARY KEY REFERENCES USERS(UID) ON DELETE CASCADE,
        ROLL       TEXT UNIQUE NOT NULL,
        SEC_ID     TEXT REFERENCES SECTIONS(SEC_ID) ON DELETE SET NULL,
        BATCH_YEAR INTEGER
    );
    """)

    # 6. Rooms / Venues
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ROOMS (
        ROOM_ID      TEXT PRIMARY KEY,
        NAME         TEXT NOT NULL,
        CAPACITY     INTEGER DEFAULT 60,
        TYPE         TEXT DEFAULT 'Classroom', -- 'Classroom', 'Lab', 'Seminar Hall'
        BUILDING     TEXT,
        IS_AVAILABLE INTEGER DEFAULT 1
    );
    """)

    # 7. Time Slots
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS TIME_SLOTS (
        SLOT_ID     TEXT PRIMARY KEY,
        DAY         TEXT NOT NULL,           -- 'Monday', 'Tuesday', etc.
        START_TIME  TEXT NOT NULL,           -- '09:00'
        END_TIME    TEXT NOT NULL,           -- '10:00'
        SLOT_NUMBER INTEGER,
        IS_BREAK    INTEGER DEFAULT 0
    );
    """)

    # 8. The core timetable assignments
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS SCHEDULE (
        SCHED_ID      TEXT PRIMARY KEY,
        SEC_ID        TEXT NOT NULL REFERENCES SECTIONS(SEC_ID) ON DELETE CASCADE,
        SUB_ID        TEXT NOT NULL REFERENCES SUBJECTS(SUB_ID) ON DELETE CASCADE,
        FID           TEXT NOT NULL REFERENCES FACULTY(FID) ON DELETE CASCADE,
        ROOM_ID       TEXT NOT NULL REFERENCES ROOMS(ROOM_ID) ON DELETE CASCADE,
        SLOT_ID       TEXT NOT NULL REFERENCES TIME_SLOTS(SLOT_ID) ON DELETE CASCADE,
        CREATED_BY    TEXT,
        CREATED_AT    TEXT DEFAULT CURRENT_TIMESTAMP,
        IS_SUBSTITUTE INTEGER DEFAULT 0,
        NOTE          TEXT
    );
    """)

    # 9. Subject-Section assignments
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS SECTION_SUBJECTS (
        ID     INTEGER PRIMARY KEY AUTOINCREMENT,
        SEC_ID TEXT REFERENCES SECTIONS(SEC_ID) ON DELETE CASCADE,
        SUB_ID TEXT REFERENCES SUBJECTS(SUB_ID) ON DELETE CASCADE,
        FID    TEXT REFERENCES FACULTY(FID) ON DELETE SET NULL,
        UNIQUE(SEC_ID, SUB_ID)
    );
    """)

    # 10. Audit Log
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS AUDIT_LOG (
        LOG_ID       INTEGER PRIMARY KEY AUTOINCREMENT,
        UID          TEXT,
        ACTION       TEXT,
        TARGET_TABLE TEXT,
        DETAILS      TEXT,
        TIMESTAMP    TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """)

    conn.commit()
    conn.close()

def first_run_check() -> bool:
    """Returns True if no admin user exists (first launch)."""
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM USERS WHERE ROLE = 'admin'")
    count = cursor.fetchone()[0]
    conn.close()
    return count == 0
