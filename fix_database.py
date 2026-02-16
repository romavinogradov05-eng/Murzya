import sqlite3
import json

def fix_duplicate_servers():
    """Удаляет дубликаты серверов из базы данных"""
    conn = sqlite3.connect('database.db')
    cursor = conn.cursor()

    # 1. Исправляем server_settings
    print("🔧 Исправляю server_settings...")
    cursor.execute('SELECT guild_id FROM server_settings GROUP BY guild_id HAVING COUNT(*) > 1')
    duplicates = cursor.fetchall()

    for dup in duplicates:
        guild_id = dup[0]
        print(f"  Удаляю дубликаты для {guild_id}")
        # Оставляем первую запись, удаляем остальные
        cursor.execute('''
            DELETE FROM server_settings 
            WHERE rowid NOT IN (
                SELECT MIN(rowid) 
                FROM server_settings 
                WHERE guild_id = ?
            ) AND guild_id = ?
        ''', (guild_id, guild_id))

    # 2. Исправляем stats
    print("🔧 Исправляю stats...")
    cursor.execute('''
        DELETE FROM stats 
        WHERE rowid NOT IN (
            SELECT MIN(rowid) 
            FROM stats 
            GROUP BY guild_id, user_id
        )
    ''')

    conn.commit()
    conn.close()
    print("✅ База данных исправлена")

if __name__ == "__main__":
    fix_duplicate_servers()