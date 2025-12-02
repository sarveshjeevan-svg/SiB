import sqlite3, os, time

DB_PATH = os.path.join("db", "learning_portal.db")

print(f"🔍 Checking database at: {DB_PATH}")
conn = sqlite3.connect(DB_PATH)
cursor = conn.cursor()

try:
    cursor.execute("ALTER TABLE user ADD COLUMN last_active FLOAT DEFAULT 0;")
    conn.commit()
    print("✅ Column 'last_active' added successfully.")
except sqlite3.OperationalError as e:
    if "duplicate column name" in str(e).lower():
        print("⚠️ Column 'last_active' already exists.")
    else:
        print("❌ Error:", e)

conn.close()
print("Done.")
