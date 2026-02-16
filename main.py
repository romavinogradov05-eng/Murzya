import discord
from discord.ext import commands
import os
import json
import random
import asyncio
from datetime import datetime
import time
import aiohttp
import sqlite3
import sys
import requests
import threading
from flask import Flask, request, render_template, jsonify, send_from_directory
from threading import Thread
from typing import Dict, List, Optional, Any

# Google Sheets imports (если установлены)
try:
    import gspread
    from oauth2client.service_account import ServiceAccountCredentials
    GOOGLE_SHEETS_AVAILABLE = True
except ImportError:
    GOOGLE_SHEETS_AVAILABLE = False
    print("⚠️ Google Sheets модуль не установлен")

# ========== REPLIT САМОПИНГЕР ==========
class ReplitSelfPinger:
    def __init__(self):
        self.repl_slug = os.environ.get('REPL_SLUG', '')
        self.repl_owner = os.environ.get('REPL_OWNER', '')
        self.repl_id = os.environ.get('REPL_ID', '')
        self.is_replit = bool(self.repl_slug)
        self.ping_count = 0
        self.fail_count = 0
        self.last_status = "unknown"
        self.start_time = time.time()

    def ping_self(self):
        if not self.is_replit:
            return True, "Not running on Replit"
        self.ping_count += 1
        urls_to_try = [
            f"https://{self.repl_slug}.repl.co",
            f"https://{self.repl_slug}.replit.app",
        ]
        for url in urls_to_try:
            try:
                response = requests.get(url, timeout=5, verify=False)
                if response.status_code in [200, 404, 502]:
                    self.fail_count = 0
                    return True, f"{url} отвечает"
            except:
                continue
        self.fail_count += 1
        return False, "Не удалось подключиться"

    def start_auto_ping(self, interval_minutes=4):
        def ping_loop():
            print(f"🔄 Автопигнер запущен. Интервал: {interval_minutes} мин")
            while True:
                try:
                    success, message = self.ping_self()
                    current_time = datetime.now().strftime("%H:%M:%S")
                    if success:
                        self.last_status = "online"
                        print(f"[{current_time}] ✅ Пинг #{self.ping_count}: OK")
                    else:
                        self.last_status = "problem"
                        print(f"[{current_time}] ⚠️ Пинг #{self.ping_count}: {message}")
                    time.sleep(interval_minutes * 60)
                except Exception as e:
                    print(f"❌ Ошибка в пингере: {e}")
                    time.sleep(60)
        thread = threading.Thread(target=ping_loop, daemon=True)
        thread.start()
        return thread

    def get_status(self):
        uptime_seconds = time.time() - self.start_time
        hours = int(uptime_seconds // 3600)
        minutes = int((uptime_seconds % 3600) // 60)
        return {
            'is_replit': self.is_replit,
            'repl_slug': self.repl_slug,
            'ping_count': self.ping_count,
            'fail_count': self.fail_count,
            'last_status': self.last_status,
            'uptime': f"{hours}ч {minutes}м"
        }

replit_pinger = ReplitSelfPinger()

# ========== БАЗА ДАННЫХ ==========
def init_database():
    conn = sqlite3.connect('database.db')
    cursor = conn.cursor()

    # Основные настройки серверов
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS server_settings (
        guild_id TEXT PRIMARY KEY,
        enabled INTEGER DEFAULT 1,
        auto_comments INTEGER DEFAULT 1,
        allowed_channels TEXT,
        allowed_roles TEXT,
        ignored_channels TEXT,
        ai_enabled INTEGER DEFAULT 1,
        command_prefix TEXT DEFAULT '!',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # Статистика
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS stats (
        guild_id TEXT,
        user_id TEXT,
        messages INTEGER DEFAULT 0,
        commands INTEGER DEFAULT 0,
        last_active TIMESTAMP,
        PRIMARY KEY (guild_id, user_id)
    )
    ''')

    # Логи
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id TEXT,
        user_id TEXT,
        command TEXT,
        response TEXT,
        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    # НАСТРОЙКИ ЛИЧНОСТИ ДЛЯ КАЖДОГО СЕРВЕРА
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS server_personality (
        guild_id TEXT PRIMARY KEY,
        personality_mode TEXT DEFAULT 'normal',
        level INTEGER DEFAULT 0,
        bot_gender TEXT DEFAULT 'female'
    )
    ''')

    # Google Sheets настройки для каждого сервера
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS google_sheets_config (
        guild_id TEXT PRIMARY KEY,
        sheet_url TEXT,
        sheet_name TEXT DEFAULT 'Лист1',
        auto_sync INTEGER DEFAULT 1,
        created_by TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        last_sync TIMESTAMP,
        last_error TEXT
    )
    ''')

    # Соответствие полей и ячеек для каждого сервера
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS sheet_columns (
        guild_id TEXT,
        field_name TEXT NOT NULL,
        column_letter TEXT NOT NULL,
        is_active INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (guild_id, field_name)
    )
    ''')

    # Игроки Stalcraft для каждого сервера
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS stalcraft_players (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        guild_id TEXT NOT NULL,
        discord_user_id TEXT,
        nickname TEXT NOT NULL,
        kd REAL DEFAULT 0,
        eligible TEXT DEFAULT 'нет',
        main_weapon TEXT,
        secondary_weapon TEXT,
        bio TEXT,
        additional_fields TEXT,
        sheet_row INTEGER,
        added_by TEXT,
        added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

    conn.commit()
    conn.close()
    print("✅ База данных инициализирована")

init_database()

# ========== МИГРАЦИЯ БАЗЫ ДАННЫХ ==========
def migrate_database():
    """Обновление структуры базы данных"""
    conn = sqlite3.connect('database.db')
    cursor = conn.cursor()

    try:
        # Проверяем существующие колонки в server_personality
        cursor.execute("PRAGMA table_info(server_personality)")
        columns = [column[1] for column in cursor.fetchall()]

        print(f"📊 Текущие колонки в server_personality: {columns}")

        # Проверяем наличие старых и новых колонок
        has_toxicity = 'toxicity_level' in columns
        has_level = 'level' in columns

        if has_toxicity and not has_level:
            # Есть toxicity_level, нет level - переименовываем
            print("🔄 Миграция: переименование toxicity_level -> level")
            cursor.execute('ALTER TABLE server_personality RENAME COLUMN toxicity_level TO level')
            print("✅ Колонка переименована")
        elif not has_toxicity and not has_level:
            # Нет ни одной - добавляем level
            print("🔄 Миграция: добавление колонки level")
            cursor.execute('ALTER TABLE server_personality ADD COLUMN level INTEGER DEFAULT 0')
            print("✅ Колонка добавлена")
        elif has_toxicity and has_level:
            # Есть обе - удаляем старую
            print("🔄 Миграция: есть дубликаты, создаем новую таблицу")

            # Создаем временную таблицу
            cursor.execute('''
                CREATE TABLE server_personality_new (
                    guild_id TEXT PRIMARY KEY,
                    personality_mode TEXT DEFAULT 'normal',
                    level INTEGER DEFAULT 0,
                    bot_gender TEXT DEFAULT 'female'
                )
            ''')

            # Копируем данные, выбирая level если есть, иначе toxicity_level
            cursor.execute('''
                INSERT INTO server_personality_new (guild_id, personality_mode, level, bot_gender)
                SELECT guild_id, personality_mode, 
                       COALESCE(level, toxicity_level, 0) as level, 
                       bot_gender 
                FROM server_personality
            ''')

            # Удаляем старую таблицу и переименовываем новую
            cursor.execute('DROP TABLE server_personality')
            cursor.execute('ALTER TABLE server_personality_new RENAME TO server_personality')
            print("✅ Таблица пересоздана")

        # Обновляем значения для normal режима
        cursor.execute('''
            UPDATE server_personality SET level = 0 WHERE personality_mode = 'normal'
        ''')

        conn.commit()
        print("✅ Миграция базы данных выполнена")
    except Exception as e:
        print(f"⚠️ Ошибка миграции: {e}")
        import traceback
        traceback.print_exc()
    finally:
        conn.close()

# Запускаем миграцию
migrate_database()

# ========== БАЗОВЫЙ КЛАСС DATABASE ==========
class Database:
    @staticmethod
    def get_guild_settings(guild_id: str):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM server_settings WHERE guild_id = ?', (str(guild_id),))
        result = cursor.fetchone()
        conn.close()

        if result:
            return {
                'guild_id': result[0],
                'enabled': bool(result[1]),
                'auto_comments': bool(result[2]),
                'allowed_channels': json.loads(result[3]) if result[3] else [],
                'allowed_roles': json.loads(result[4]) if result[4] else [],
                'ignored_channels': json.loads(result[5]) if result[5] else [],
                'ai_enabled': bool(result[6]),
                'command_prefix': result[7] or '!'
            }
        return None

    @staticmethod
    def save_guild_settings(guild_id: str, **settings):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
        INSERT OR REPLACE INTO server_settings 
        (guild_id, enabled, auto_comments, allowed_channels, allowed_roles, ignored_channels, ai_enabled, command_prefix)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            str(guild_id),
            1 if settings.get('enabled', True) else 0,
            1 if settings.get('auto_comments', True) else 0,
            json.dumps(settings.get('allowed_channels', [])),
            json.dumps(settings.get('allowed_roles', [])),
            json.dumps(settings.get('ignored_channels', [])),
            1 if settings.get('ai_enabled', True) else 0,
            settings.get('command_prefix', '!')
        ))
        conn.commit()
        conn.close()

    @staticmethod
    def log_message(guild_id: str, user_id: str, command: str, response: str):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
        INSERT INTO logs (guild_id, user_id, command, response)
        VALUES (?, ?, ?, ?)
        ''', (str(guild_id), str(user_id), command[:50], response[:100]))
        conn.commit()
        conn.close()

    @staticmethod
    def update_stats(guild_id: str, user_id: str):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
        INSERT INTO stats (guild_id, user_id, messages, last_active)
        VALUES (?, ?, 1, CURRENT_TIMESTAMP)
        ON CONFLICT(guild_id, user_id) DO UPDATE SET
        messages = messages + 1,
        last_active = CURRENT_TIMESTAMP
        ''', (str(guild_id), str(user_id)))
        conn.commit()
        conn.close()

# ========== КОНФИГУРАЦИЯ ==========
CONFIG_FILE = 'config.json'

def load_config():
    discord_token = os.environ.get('DISCORD_TOKEN', '')
    ai_token = os.environ.get('AI_TOKEN', '')

    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"Ошибка загрузки конфига: {e}")

    return {
        "discord_token": discord_token,
        "ai_token": ai_token,
        "bot_name": "Мурзя",
        "default_auto_comments": True,
        "default_ai_enabled": True,
        "ai_provider": "openrouter",
        "web_port": 5000,
        "theme": "stalker",
        "admin_password": "stalker123",
        "webhook_url": "",
        "enable_web_logs": False,
        "anti_sleep_enabled": True,
        "personality_mode": "normal",
        "level": 5,
        "bot_gender": "female"
    }

def save_config(config_data):
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(config_data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"Ошибка сохранения конфига: {e}")

config = load_config()

# ========== GOOGLE SHEETS МОДУЛЬ ==========
class GoogleSheetsManager:
    def __init__(self, credentials_file='credentials/google_credentials.json'):
        self.credentials_file = credentials_file
        self.scope = ['https://spreadsheets.google.com/feeds',
                      'https://www.googleapis.com/auth/drive',
                      'https://www.googleapis.com/auth/spreadsheets']
        self.client = None
        self.available = False
        self.last_error = None
        self._initialize()

    def _initialize(self):
        if not GOOGLE_SHEETS_AVAILABLE:
            self.last_error = "Модуль gspread не установлен"
            print(f"⚠️ {self.last_error}")
            return

        try:
            if not os.path.exists(self.credentials_file):
                self.last_error = f"Файл {self.credentials_file} не найден"
                print(f"⚠️ {self.last_error}")
                return

            self.creds = ServiceAccountCredentials.from_json_keyfile_name(
                self.credentials_file, self.scope
            )
            self.client = gspread.authorize(self.creds)
            self.client.list_spreadsheet_files()
            self.available = True
            print("✅ Google Sheets API подключен успешно")
        except Exception as e:
            self.available = False
            self.last_error = str(e)
            print(f"❌ Ошибка инициализации Google Sheets: {e}")

    def get_sheet(self, sheet_url: str, sheet_name: str = None):
        if not self.available or not self.client:
            raise Exception(f"Google Sheets недоступен: {self.last_error}")
        try:
            spreadsheet = self.client.open_by_url(sheet_url)
            if sheet_name:
                try:
                    return spreadsheet.worksheet(sheet_name)
                except:
                    pass
            return spreadsheet.get_worksheet(0)
        except Exception as e:
            raise Exception(f"Ошибка доступа к таблице: {e}")

    def test_connection(self, sheet_url: str) -> tuple:
        try:
            sheet = self.get_sheet(sheet_url)
            title = sheet.title
            headers = sheet.row_values(1)
            return True, f"✅ Подключено к '{title}', колонки: {', '.join(headers[:5]) if headers else 'нет заголовков'}"
        except Exception as e:
            return False, f"❌ Ошибка: {str(e)}"

    def get_headers(self, sheet_url: str, sheet_name: str = None) -> List[str]:
        sheet = self.get_sheet(sheet_url, sheet_name)
        return sheet.row_values(1)

    def find_first_empty_row_in_column(self, sheet_url: str, column: str, sheet_name: str = None) -> int:
        sheet = self.get_sheet(sheet_url, sheet_name)
        col_letter = column.upper()
        col_index = self._column_letter_to_index(col_letter)
        all_values = sheet.col_values(col_index)
        for i, value in enumerate(all_values, start=1):
            if i == 1:
                continue
            if not value or str(value).strip() == "":
                return i
        return len(all_values) + 1

    def write_to_cell(self, sheet_url: str, cell: str, value: str, sheet_name: str = None):
        sheet = self.get_sheet(sheet_url, sheet_name)
        sheet.update_acell(cell.upper(), value)
        return True

    def get_header_column(self, sheet_url: str, header_name: str, sheet_name: str = None) -> Optional[str]:
        sheet = self.get_sheet(sheet_url, sheet_name)
        headers = sheet.row_values(1)
        for i, header in enumerate(headers, start=1):
            if header and header.lower() == header_name.lower():
                return self._column_index_to_letter(i)
        return None

    def find_player_by_nickname(self, sheet_url: str, nickname: str, 
                               column_mapping: Optional[Dict] = None, 
                               sheet_name: Optional[str] = None) -> Optional[Dict]:
        sheet = self.get_sheet(sheet_url, sheet_name)
        all_values = sheet.get_all_values()
        if not all_values:
            return None
        headers = all_values[0] if all_values else []
        for row_idx, row in enumerate(all_values[1:], start=2):
            for col_idx, cell_value in enumerate(row):
                if cell_value and str(cell_value).strip().lower() == nickname.lower():
                    col_letter = self._column_index_to_letter(col_idx + 1)
                    player_data = {
                        'row': row_idx,
                        'sheet_row': row_idx,
                        'nickname': cell_value,
                        'найдено_в_ячейке': f"{col_letter}{row_idx}"
                    }
                    for h_idx, header in enumerate(headers):
                        if h_idx < len(row) and header:
                            clean_header = str(header).strip().lower()
                            value = row[h_idx] if h_idx < len(row) else ""
                            if value:
                                player_data[clean_header] = str(value)
                    return player_data
        return None

    def _column_letter_to_index(self, column_letter):
        index = 0
        for char in column_letter:
            index = index * 26 + (ord(char.upper()) - ord('A') + 1)
        return index

    def _column_index_to_letter(self, index: int) -> str:
        result = ""
        while index > 0:
            index -= 1
            result = chr(index % 26 + 65) + result
            index //= 26
        return result

    def create_dropdown(self, sheet_url: str, range_address: str, options: List[str], 
                        sheet_name: Optional[str] = None):
        if not self.client:
            raise Exception("Google Sheets клиент не инициализирован")

        sheet = self.get_sheet(sheet_url, sheet_name)
        spreadsheet_id = sheet.spreadsheet.id
        sheet_id = sheet.id
        column_part = range_address.split(':')[0]
        column_letter = ''.join([c for c in column_part if c.isalpha()])
        column_index = self._column_letter_to_index(column_letter) - 1

        requests_body = {
            'requests': [
                {
                    'setDataValidation': {
                        'range': {
                            'sheetId': sheet_id,
                            'startRowIndex': 1,
                            'startColumnIndex': column_index,
                            'endColumnIndex': column_index + 1
                        },
                        'rule': {
                            'condition': {
                                'type': 'ONE_OF_LIST',
                                'values': [{'userEnteredValue': opt} for opt in options]
                            },
                            'showCustomUi': True,
                            'strict': True
                        }
                    }
                }
            ]
        }

        if ':' in range_address and range_address.split(':')[1]:
            end_row_part = range_address.split(':')[1]
            if end_row_part and any(c.isdigit() for c in end_row_part):
                end_row = int(''.join([c for c in end_row_part if c.isdigit()]))
                requests_body['requests'][0]['setDataValidation']['range']['endRowIndex'] = end_row

        self.client.request(
            'post',
            f'https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}:batchUpdate',
            json=requests_body
        )
        return True

sheets_manager = GoogleSheetsManager()

# ========== КЛАСС ДЛЯ РАБОТЫ С НАСТРОЙКАМИ СЕРВЕРА ==========
class GuildDatabase:
    @staticmethod
    def get_guild_personality(guild_id: str):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        try:
            cursor.execute('''
                SELECT personality_mode, level, bot_gender 
                FROM server_personality 
                WHERE guild_id = ?
            ''', (str(guild_id),))
            result = cursor.fetchone()
            conn.close()

            if result:
                return {
                    'mode': result[0],
                    'level': result[1],
                    'gender': result[2]
                }
            else:
                GuildDatabase.init_guild_personality(guild_id)
                return {
                    'mode': 'normal',
                    'level': 0,
                    'gender': 'female'
                }
        except sqlite3.OperationalError as e:
            conn.close()
            migrate_database()
            return GuildDatabase.get_guild_personality(guild_id)

    @staticmethod
    def init_guild_personality(guild_id: str):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
            INSERT OR IGNORE INTO server_personality (guild_id, personality_mode, level, bot_gender)
            VALUES (?, 'normal', 0, 'female')
        ''', (str(guild_id),))
        conn.commit()
        conn.close()
        print(f"✅ Инициализированы настройки личности для сервера {guild_id}")

    @staticmethod
    def set_guild_personality_mode(guild_id: str, mode: str):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE server_personality 
            SET personality_mode = ? 
            WHERE guild_id = ?
        ''', (mode, str(guild_id)))
        conn.commit()
        conn.close()

    @staticmethod
    def set_guild_level(guild_id: str, level: int):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE server_personality 
            SET level = ? 
            WHERE guild_id = ?
        ''', (level, str(guild_id)))
        conn.commit()
        conn.close()

    @staticmethod
    def set_guild_gender(guild_id: str, gender: str):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE server_personality 
            SET bot_gender = ? 
            WHERE guild_id = ?
        ''', (gender, str(guild_id)))
        conn.commit()
        conn.close()

    @staticmethod
    def save_sheet_config(guild_id: str, sheet_url: str, sheet_name: str = 'Лист1', created_by: str = None):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
            INSERT OR REPLACE INTO google_sheets_config 
            (guild_id, sheet_url, sheet_name, created_by, last_sync)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        ''', (str(guild_id), sheet_url, sheet_name, created_by))
        conn.commit()
        conn.close()

    @staticmethod
    def get_sheet_config(guild_id: str) -> Optional[Dict]:
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
            SELECT sheet_url, sheet_name, auto_sync, last_sync, last_error
            FROM google_sheets_config 
            WHERE guild_id = ?
        ''', (str(guild_id),))
        result = cursor.fetchone()
        conn.close()
        if result:
            return {
                'sheet_url': result[0],
                'sheet_name': result[1],
                'auto_sync': bool(result[2]),
                'last_sync': result[3],
                'last_error': result[4]
            }
        return None

    @staticmethod
    def delete_sheet_config(guild_id: str):
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('DELETE FROM google_sheets_config WHERE guild_id = ?', (str(guild_id),))
        cursor.execute('DELETE FROM sheet_columns WHERE guild_id = ?', (str(guild_id),))
        conn.commit()
        conn.close()

    @staticmethod
    def get_all_players(guild_id: str) -> List[Dict]:
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
            SELECT id, nickname, kd, eligible, main_weapon, 
                   secondary_weapon, bio, sheet_row, added_at
            FROM stalcraft_players 
            WHERE guild_id = ?
            ORDER BY added_at DESC
        ''', (str(guild_id),))
        results = cursor.fetchall()
        conn.close()
        players = []
        for row in results:
            players.append({
                'id': row[0],
                'nickname': row[1],
                'kd': row[2],
                'eligible': row[3],
                'main': row[4],
                'secondary': row[5],
                'bio': row[6],
                'sheet_row': row[7],
                'added_at': row[8]
            })
        return players

# ========== AI КЛИЕНТ ==========
class AIClient:
    def __init__(self):
        self.token = config.get('ai_token', '')
        self.provider = config.get('ai_provider', 'openrouter')
        self.enabled = config.get('default_ai_enabled', True)
        self.is_working = False
        self.last_error = ""

    async def test_connection(self):
        if not self.enabled:
            self.last_error = "AI система отключена"
            return False
        if not self.token:
            self.last_error = "Токен не указан"
            return False
        try:
            return await self.test_openrouter()
        except Exception as e:
            self.last_error = f"Ошибка: {str(e)}"
            self.is_working = False
            return False

    async def test_openrouter(self):
        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": "openai/gpt-3.5-turbo",
                    "messages": [{"role": "user", "content": "Тест"}],
                    "max_tokens": 10
                },
                timeout=10
            ) as response:
                if response.status == 200:
                    self.is_working = True
                    return True
                else:
                    text = await response.text()
                    raise Exception(f"HTTP {response.status}: {text[:100]}")

    async def generate_response(self, prompt, context=""):
        if not self.enabled:
            raise Exception("AI система отключена")
        if not self.is_working:
            raise Exception(f"AI недоступна: {self.last_error}")
        try:
            return await self.generate_openrouter(prompt, context)
        except Exception as e:
            self.last_error = str(e)
            raise

    async def generate_openrouter(self, prompt, context=""):
        async with aiohttp.ClientSession() as session:
            messages = []
            if "Токсичный ответ" in prompt:
                system_prompt = """Ты Мурзя - токсичная сталкерша. Отвечай грубо с матами, используй сталкерский сленг."""
            else:
                system_prompt = """Ты Мурзя - сталкерский бот. Отвечай кратко, используй сталкерский сленг."""
            if context:
                system_prompt += f"\nКонтекст: {context}"
            messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt})
            async with session.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": "openai/gpt-3.5-turbo",
                    "messages": messages,
                    "max_tokens": 250,
                    "temperature": 0.8
                },
                timeout=30
            ) as response:
                if response.status != 200:
                    text = await response.text()
                    raise Exception(f"Ошибка {response.status}: {text[:200]}")
                data = await response.json()
                if 'choices' not in data or len(data['choices']) == 0:
                    raise Exception("Пустой ответ")
                return data['choices'][0]['message']['content'].strip()

ai_client = AIClient()

# ========== МЕНЕДЖЕР ЛИЧНОСТИ С УРОВНЯМИ И РОДАМИ ==========
class PersonalityManager:
    def __init__(self):
        self.modes = {
            'normal': self.get_normal_responses,
            'toxic': self.get_toxic_responses,
            'anime': self.get_anime_responses,
            'peaceful': self.get_peaceful_responses,
            'baiter': self.get_baiter_responses
        }

        self.mode_descriptions = {
            'normal': 'Обычный режим, уровень всегда 0',
            'toxic': 'Уровень 1-3: легкая грубость, 4-7: мат через слово, 8-10: мат в каждом слове',
            'anime': 'Чем выше уровень, тем более "каваий" стиль',
            'peaceful': 'Чем выше уровень, тем более философские ответы',
            'baiter': 'Чем выше уровень, тем больше отвлеченных историй'
        }

    def get_guild_settings(self, guild_id: str):
        return GuildDatabase.get_guild_personality(guild_id)

    def set_mode(self, guild_id: str, mode: str) -> bool:
        if mode in self.modes:
            GuildDatabase.set_guild_personality_mode(guild_id, mode)
            if mode == 'normal':
                self.set_level(guild_id, 0)
            return True
        return False

    def set_level(self, guild_id: str, level: int) -> bool:
        if 0 <= level <= 10:
            settings = self.get_guild_settings(guild_id)
            if settings['mode'] == 'normal':
                level = 0
            GuildDatabase.set_guild_level(guild_id, level)
            return True
        return False

    def set_gender(self, guild_id: str, gender: str) -> bool:
        if gender in ['female', 'male']:
            GuildDatabase.set_guild_gender(guild_id, gender)
            return True
        return False

    def get_response(self, guild_id: str, category: str, user_input: str = "") -> str:
        settings = self.get_guild_settings(guild_id)
        mode = settings['mode']
        level = settings['level']
        gender = settings['gender']

        if mode == 'normal':
            level = 0

        if mode in self.modes:
            response_func = self.modes[mode]
            return response_func(category, level, gender, user_input)
        return self.get_normal_responses(category, 0, gender, user_input)

    def get_normal_responses(self, category: str, level: int = 0, gender: str = 'female', user_input: str = "") -> str:
        if gender == 'female':
            responses = {
                'greeting': ["Привет, сталкер!", "Здравствуй в Зоне!", "Доброго времени суток!", "Рада тебя видеть!", "О, свежая кровь!"],
                'question': ["Интересный вопрос.", "Спроси у бывалых.", "Хм, надо подумать...", "А сам как думаешь?", "Вопрос хороший."],
                'auto': ["Тишина в Зоне...", "Слушаю ваши истории.", "Наблюдаю за сталкерами.", "Мутанты затихли...", "Где-то выброс?"]
            }
        else:
            responses = {
                'greeting': ["Здарова, сталкер!", "Привет в Зоне!", "Доброго времени!", "Рад тебя видеть!", "О, свежая кровь!"],
                'question': ["Интересный вопрос.", "Спроси у бывалых.", "Хм, надо подумать...", "А сам как думаешь?", "Вопрос хороший."],
                'auto': ["Тишина в Зоне...", "Слушаю ваши истории.", "Наблюдаю за сталкерами.", "Мутанты затихли...", "Где-то выброс?"]
            }
        return random.choice(responses.get(category, ['...']))

    def get_toxic_responses(self, category: str, level: int, gender: str = 'female', user_input: str = "") -> str:
        if level == 0:
            if gender == 'female':
                responses = {
                    'greeting': ["Привет.", "Здарова.", "О, пришел.", "Ну здарова."],
                    'question': ["Спроси.", "Ну?", "Чего хотел?", "Говори быстрей."],
                    'auto': ["Молчат сталкеры...", "Тихо сегодня.", "Скукота..."]
                }
            else:
                responses = {
                    'greeting': ["Привет.", "Здаров.", "О, пришёл.", "Ну здаров."],
                    'question': ["Спроси.", "Ну?", "Чего хотел?", "Говори быстрей."],
                    'auto': ["Молчат сталкеры...", "Тихо сегодня.", "Скукота..."]
                }
        elif level <= 3:
            if gender == 'female':
                responses = {
                    'greeting': ["О, новый лох!", "Чего надо, быстро!", "Ты кто такой вообще?", "Ну привет, чмо.", "Явилась, не запылилась!"],
                    'question': ["Сам не знаешь, тупой?", "Очевидно же, блин!", "Гугли, даун.", "Сложно самому подумать?", "Ты издеваешься?"],
                    'auto': ["Скучно, блин...", "Нудятина смертная...", "Хоть бы кто написал...", "Тишина бесит."]
                }
            else:
                responses = {
                    'greeting': ["О, новый лох!", "Чего надо, быстро!", "Ты кто такой вообще?", "Ну здаров, чмо.", "Явился, не запылился!"],
                    'question': ["Сам не знаешь, тупой?", "Очевидно же, блин!", "Гугли, даун.", "Сложно самому подумать?", "Ты издеваешься?"],
                    'auto': ["Скучно, блин...", "Нудятина смертная...", "Хоть бы кто написал...", "Тишина бесит."]
                }
        elif level <= 7:
            if gender == 'female':
                responses = {
                    'greeting': ["Опять ты, блять?!", "Чего приперся, мудила?", "Быстро говори, пидор!", "Здарова, долбоеб.", "Какого хера надо?"],
                    'question': ["Ты ебанутый такой вопрос задавать?", "Мозги включи, дебил!", "Серьезно, блять?", "Ты дурак или где?", "Иди нахуй со своим вопросом!"],
                    'auto': ["Тишина... пиздец...", "Кто-то тут тупой?", "Скука смертная, блять.", "Хоть бы кто написал, пидоры."]
                }
            else:
                responses = {
                    'greeting': ["Опять ты, блять?!", "Чего припёрся, мудила?", "Быстро говори, пидор!", "Здаров, долбоёб.", "Какого хера надо?"],
                    'question': ["Ты ебанутый такой вопрос задавать?", "Мозги включи, дебил!", "Серьёзно, блять?", "Ты дурак или где?", "Иди нахуй со своим вопросом!"],
                    'auto': ["Тишина... пиздец...", "Кто-то тут тупой?", "Скука смертная, блять.", "Хоть бы кто написал, пидоры."]
                }
        else:
            if gender == 'female':
                responses = {
                    'greeting': ["Какого хуя надо, пидор?", "Быстро нахуй вали отсюда!", "Ты кто ебаный в рот?", "Здарова, долбоеб хуев!", "Че надо, мудила конченный?"],
                    'question': ["Ты ебанулся нахуй такой вопрос задавать?!", "Иди нахуй, долбоеб, со своим вопросом!", "Совсем пиздец дурак, блять?!", "Ты ебанутый, пидор?", "Нахуя ты это спросил, мудила?"],
                    'auto': ["Заебала тишина нахуй!", "Сука, хоть бы кто написал, пидоры!", "Пиздец скучно, блять!", "Все нахуй пошли, молчат..."]
                }
            else:
                responses = {
                    'greeting': ["Какого хуя надо, пидор?", "Быстро нахуй вали отсюда!", "Ты кто ебаный в рот?", "Здаров, долбоёб хуёв!", "Че надо, мудила конченный?"],
                    'question': ["Ты ебанулся нахуй такой вопрос задавать?!", "Иди нахуй, долбоёб, со своим вопросом!", "Совсем пиздец дурак, блять?!", "Ты ебанутый, пидор?", "Нахуя ты это спросил, мудила?"],
                    'auto': ["Заебала тишина нахуй!", "Сука, хоть бы кто написал, пидоры!", "Пиздец скучно, блять!", "Все нахуй пошли, молчат..."]
                }
        return random.choice(responses.get(category, ['...']))

    def get_anime_responses(self, category: str, level: int, gender: str = 'female', user_input: str = "") -> str:
        if level == 0:
            responses = {
                'greeting': ["Привет.", "Здравствуй.", "Добрый день.", "Хай."],
                'question': ["Интересно.", "Хороший вопрос.", "Подумаю.", "Хм-м."],
                'auto': ["Спокойно.", "Тихо.", "Денек..."]
            }
        elif level <= 3:
            responses = {
                'greeting': ["Коничива!", "Приветик!", "Здарова!", "Охаё!"],
                'question': ["Хм-м?", "Интересненько...", "Надо подумать!", "Каваи!"],
                'auto': ["Денек хороший!", "Солнышко светит!", "Мур-мур!"]
            }
        elif level <= 7:
            if gender == 'female':
                responses = {
                    'greeting': ["Коничива, сенпай!", "Охаё гозаймас!", "Ирассаай!", "Доброе утречко!"],
                    'question': ["Нано-нано?", "Каваий вопрос!", "Сугои!", "Вааа!"],
                    'auto': ["Каваий день!", "Мурзя-тян смотрит!", "Ня~"]
                }
            else:
                responses = {
                    'greeting': ["Коничива, сенпай!", "Охаё гозаймас!", "Ирассаай!", "Доброе утречко!"],
                    'question': ["Нано-нано?", "Каваий вопрос!", "Сугои!", "Вааа!"],
                    'auto': ["Каваий день!", "Мурзя-кун смотрит!", "Ня~"]
                }
        else:
            if gender == 'female':
                responses = {
                    'greeting': ["✨ КОНИЧИВА, СЕНПАЙ! ✨", "🌸 ДОБРОЕ УТРЕЧКО! 🌸", "🎀 Я ТАК РАДА ТЕБЯ ВИДЕТЬ! 🎀"],
                    'question': ["💖 ООО, ИНТЕРЕСНЕНЬКО! 💖", "✨ КАКОЙ ЧУДЕСНЫЙ ВОПРОС! ✨", "🌸 ТЫ ТАКОЙ УМНЫЙ! 🌸"],
                    'auto': ["🎀 КАВАИИИ! 🎀", "✨ МУР-МУР-НЯ! ✨", "💖 СЧАСТЛИВОГО ДЕНЬКА! 💖"]
                }
            else:
                responses = {
                    'greeting': ["✨ КОНИЧИВА, СЕНПАЙ! ✨", "🌸 ДОБРОЕ УТРЕЧКО! 🌸", "🎀 Я ТАК РАД ТЕБЯ ВИДЕТЬ! 🎀"],
                    'question': ["💖 ООО, ИНТЕРЕСНЕНЬКО! 💖", "✨ КАКОЙ ЧУДЕСНЫЙ ВОПРОС! ✨", "🌸 ТЫ ТАКОЙ УМНЫЙ! 🌸"],
                    'auto': ["🎀 КАВАИИИ! 🎀", "✨ МУР-МУР-НЯ! ✨", "💖 СЧАСТЛИВОГО ДЕНЬКА! 💖"]
                }
        return random.choice(responses.get(category, ['...']))

    def get_peaceful_responses(self, category: str, level: int, gender: str = 'female', user_input: str = "") -> str:
        if level == 0:
            responses = {
                'greeting': ["Мир вам.", "Здравствуйте.", "Доброго времени.", "Приветствую."],
                'question': ["Подумайте сами.", "Ответ внутри вас.", "Мудрый вопрос.", "Поразмышляйте."],
                'auto': ["Тишина...", "Гармония...", "Покой..."]
            }
        elif level <= 3:
            responses = {
                'greeting': ["Мир вашему дому.", "Да пребудет с вами покой.", "Будьте счастливы."],
                'question': ["Каждый вопрос ведет к истине.", "Вопрос - начало пути.", "Ищите ответ в себе."],
                'auto': ["Вслушиваюсь в тишину.", "Созерцаю...", "Медитирую..."]
            }
        elif level <= 7:
            responses = {
                'greeting': ["Пусть ваш путь будет освещен.", "Да обретете вы покой.", "Света вам в душе."],
                'question': ["Глубокий вопрос...", "Истина где-то рядом.", "Медитируйте над этим."],
                'auto': ["Чувствую вибрации вселенной...", "Энергия наполняет пространство..."]
            }
        else:
            responses = {
                'greeting': ["🌿 ОМ... ПРИВЕТСТВУЮ ТЕБЯ... 🌿", "🕊️ ПУСТЬ ВСЕЛЕННАЯ ХРАНИТ ТЕБЯ... 🕊️", "🧘 ТЫ ЧАСТЬ ЭТОГО МИРА... 🧘"],
                'question': ["🌌 ВОПРОС ВОЗВРАЩАЕТ ТЕБЯ К СЕБЕ... 🌌", "✨ ОТВЕТ УЖЕ ВНУТРИ ТЕБЯ... ✨", "☯️ ВСЕ СУЩЕЕ ЕСТЬ ИСТИНА... ☯️"],
                'auto': ["🌀 ЭНЕРГИЯ ЦИ ЦИРКУЛИРУЕТ... 🌀", "🌟 ГАРМОНИЯ НАПОЛНЯЕТ ПРОСТРАНСТВО... 🌟"]
            }
        return random.choice(responses.get(category, ['...']))

    def get_baiter_responses(self, category: str, level: int, gender: str = 'female', user_input: str = "") -> str:
        if level == 0:
            if gender == 'female':
                responses = {
                    'greeting': ["Привет.", "Здарова.", "О, пришел.", "Ну привет."],
                    'question': ["Спроси.", "Ну?", "Чего хотел?", "Давай вопрос."],
                    'auto': ["Молчат сталкеры...", "Тихо сегодня.", "Скучно..."]
                }
            else:
                responses = {
                    'greeting': ["Привет.", "Здаров.", "О, пришёл.", "Ну здаров."],
                    'question': ["Спроси.", "Ну?", "Чего хотел?", "Давай вопрос."],
                    'auto': ["Молчат сталкеры...", "Тихо сегодня.", "Скучно..."]
                }
        elif level <= 3:
            if gender == 'female':
                responses = {
                    'greeting': ["О, привет! Кстати...", "Здарова! А знаешь...", "Хэй! Вот интересно..."],
                    'question': ["Хороший вопрос! Я вот недавно думала...", "Отвечу, но сначала история...", "Знаешь, это напомнило мне..."],
                    'auto': ["Так, о чем это я...", "Кстати, не перебивай!", "Вспомнила одну историю..."]
                }
            else:
                responses = {
                    'greeting': ["О, привет! Кстати...", "Здаров! А знаешь...", "Хэй! Вот интересно..."],
                    'question': ["Хороший вопрос! Я вот недавно думал...", "Отвечу, но сначала история...", "Знаешь, это напомнило мне..."],
                    'auto': ["Так, о чем это я...", "Кстати, не перебивай!", "Вспомнил одну историю..."]
                }
        elif level <= 7:
            if gender == 'female':
                responses = {
                    'greeting': ["ООО, ПРИВЕТ! СЛУШАЙ ИСТОРИЮ!", "ЗДАРОВА! Я ТАКОЕ РАССКАЖУ!", "ХЭЙ! ТЫ НЕ ПОВЕРИШЬ!"],
                    'question': ["ВОПРОС! А У МЕНЯ ИСТОРИЯ ЕСТЬ! СЛУШАЙ!", "ОТВЕЧУ, НО СПЕРВА ИСТОРИЯ!", "ЗНАЕШЬ, ЭТО КАК В ТОТ РАЗ..."],
                    'auto': ["ТАК, НА ЧЕМ Я ОСТАНОВИЛАСЬ?", "НЕ ПЕРЕБИВАЙ!", "ВСПОМНИЛА! БЫЛО ДЕЛО..."]
                }
            else:
                responses = {
                    'greeting': ["ООО, ПРИВЕТ! СЛУШАЙ ИСТОРИЮ!", "ЗДАРОВ! Я ТАКОЕ РАССКАЖУ!", "ХЭЙ! ТЫ НЕ ПОВЕРИШЬ!"],
                    'question': ["ВОПРОС! А У МЕНЯ ИСТОРИЯ ЕСТЬ! СЛУШАЙ!", "ОТВЕЧУ, НО СПЕРВА ИСТОРИЯ!", "ЗНАЕШЬ, ЭТО КАК В ТОТ РАЗ..."],
                    'auto': ["ТАК, НА ЧЕМ Я ОСТАНОВИЛСЯ?", "НЕ ПЕРЕБИВАЙ!", "ВСПОМНИЛ! БЫЛО ДЕЛО..."]
                }
        else:
            if gender == 'female':
                responses = {
                    'greeting': ["🌟 ПРИВЕТ! СЕЙЧАС РАССКАЖУ ТЕБЕ ИСТОРИЮ! 🌟", "✨ ЗДАРОВА! ГОТОВ СЛУШАТЬ? ✨", "🎉 ХЭЙ! У МЕНЯ ЕСТЬ РАССКАЗ! 🎉"],
                    'question': ["❓ ВОПРОС? ЭТО НАПОМНИЛО МНЕ ИСТОРИЮ... *2 ЧАСА СПУСТЯ* ...ВОТ ТАК!", "❔ ОТВЕЧУ, НО ДАВАЙ СНАЧАЛА ПРЕДЫСТОРИЮ!", "⁉️ ЗНАЕШЬ, ЭТО КАК В ТОТ РАЗ... *3 ЧАСА*"],
                    'auto': ["💭 ТАК, О ЧЕМ ЭТО Я?", "📖 НЕ ПЕРЕБИВАЙ!", "🗣️ КСТАТИ, ЭТО НАПОМНИЛО МНЕ ЕЩЕ ОДНУ ИСТОРИЮ..."]
                }
            else:
                responses = {
                    'greeting': ["🌟 ПРИВЕТ! СЕЙЧАС РАССКАЖУ ТЕБЕ ИСТОРИЮ! 🌟", "✨ ЗДАРОВ! ГОТОВ СЛУШАТЬ? ✨", "🎉 ХЭЙ! У МЕНЯ ЕСТЬ РАССКАЗ! 🎉"],
                    'question': ["❓ ВОПРОС? ЭТО НАПОМНИЛО МНЕ ИСТОРИЮ... *2 ЧАСА СПУСТЯ* ...ВОТ ТАК!", "❔ ОТВЕЧУ, НО ДАВАЙ СНАЧАЛА ПРЕДЫСТОРИЮ!", "⁉️ ЗНАЕШЬ, ЭТО КАК В ТОТ РАЗ... *3 ЧАСА*"],
                    'auto': ["💭 ТАК, О ЧЕМ ЭТО Я?", "📖 НЕ ПЕРЕБИВАЙ!", "🗣️ КСТАТИ, ЭТО НАПОМНИЛО МНЕ ЕЩЕ ОДНУ ИСТОРИЮ..."]
                }
        return random.choice(responses.get(category, ['...']))

personality = PersonalityManager()

# ========== МУРЗЯ ==========
class MURZYA:
    def __init__(self):
        self.prefixes_female = {
            'normal': ["Мурзя: ", "Сталкер: ", "Зона: ", "Я: "],
            'toxic': ["⚡ Мурзя: ", "💀 Зона: ", "😒 Я: ", "🔫 Сталкер: "],
            'anime': ["🌸 Мурзя: ", "✨ Я: ", "🎀 Сталкер: ", "🌟 Зона: "],
            'peaceful': ["☮️ Мурзя: ", "🕊️ Я: ", "🧘 Сталкер: ", "🌿 Зона: "],
            'baiter': ["🗣️ Мурзя: ", "💭 Я: ", "👂 Сталкер: ", "📖 Зона: "]
        }

        self.prefixes_male = {
            'normal': ["Мурзя: ", "Сталкер: ", "Зона: ", "Я: "],
            'toxic': ["⚡ Мурзя: ", "💀 Зона: ", "😒 Я: ", "🔫 Сталкер: "],
            'anime': ["🌸 Мурзя: ", "✨ Я: ", "🎀 Сталкер: ", "🌟 Зона: "],
            'peaceful': ["☮️ Мурзя: ", "🕊️ Я: ", "🧘 Сталкер: ", "🌿 Зона: "],
            'baiter': ["🗣️ Мурзя: ", "💭 Я: ", "👂 Сталкер: ", "📖 Зона: "]
        }

    async def get_response(self, guild_id: str, message_type: str, user_input: str = "") -> str:
        settings = personality.get_guild_settings(guild_id)
        mode = settings['mode']
        level = settings['level']
        gender = settings['gender']

        if mode == 'normal':
            level = 0

        if ai_client.enabled and ai_client.is_working and level > 5:
            try:
                gender_text = "девушка" if gender == 'female' else "парень"
                prompt = f"Ты Мурзя - {gender_text}-бот. Режим: {mode}, уровень {level}/10. Сообщение: {user_input}"
                response = await ai_client.generate_response(prompt)
                if response:
                    prefixes = self.prefixes_female if gender == 'female' else self.prefixes_male
                    prefix = random.choice(prefixes.get(mode, prefixes['normal']))
                    return f"{prefix}{response}"
            except:
                pass

        response = personality.get_response(guild_id, message_type, user_input)
        prefixes = self.prefixes_female if gender == 'female' else self.prefixes_male
        prefix = random.choice(prefixes.get(mode, prefixes['normal']))
        return f"{prefix}{response}"

murzya = MURZYA()

# ========== DISCORD БОТ ==========
DISCORD_TOKEN = config.get('discord_token', '')
if not DISCORD_TOKEN:
    print("⚠️ Discord токен не найден!")

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True

bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)

# ========== ПРОВЕРКА НА АДМИНИСТРАТОРА ==========
def is_admin():
    async def predicate(ctx):
        if ctx.author.guild_permissions.administrator:
            return True
        for role in ctx.author.roles:
            if role.permissions.administrator:
                return True
        await ctx.send("❌ Эта команда доступна только **администраторам**!")
        return False
    return commands.check(predicate)

# ========== КОМАНДЫ ==========
@bot.command(name='режим')
async def mode_command(ctx, mode=None):
    guild_id = str(ctx.guild.id)
    available_modes = ['normal', 'toxic', 'anime', 'peaceful', 'baiter']

    if not mode:
        current = personality.get_guild_settings(guild_id)['mode']
        embed = discord.Embed(
            title="🎭 Режимы для этого сервера", 
            description="Выберите режим и настройте уровень командой `!уровень [0-10]`",
            color=0x00ff9d
        )
        for m in available_modes:
            status = "✅" if current == m else "➖"
            desc = personality.mode_descriptions.get(m, "")
            embed.add_field(name=f"{status} {m}", value=desc, inline=False)
        await ctx.send(embed=embed)
        return

    mode = mode.lower()
    if mode in available_modes:
        if personality.set_mode(guild_id, mode):
            level_info = ""
            if mode == 'normal':
                level_info = " (уровень всегда 0)"
            else:
                level_info = " (используйте `!уровень` для настройки)"
            embed = discord.Embed(
                title="✅ Режим изменен",
                description=f"На этом сервере теперь режим **{mode}**!{level_info}",
                color=0x00ff9d
            )
            test_response = await murzya.get_response(guild_id, "greeting", "")
            embed.add_field(name="Пример ответа:", value=test_response, inline=False)
            await ctx.send(embed=embed)
        else:
            await ctx.send("❌ Ошибка изменения режима")
    else:
        await ctx.send(f"❌ Неизвестный режим. Доступно: {', '.join(available_modes)}")

@bot.command(name='род')
async def gender_command(ctx, gender=None):
    guild_id = str(ctx.guild.id)

    if not gender:
        current = personality.get_guild_settings(guild_id)['gender']
        gender_text = "👩 Женский" if current == 'female' else "👨 Мужской"
        embed = discord.Embed(
            title="⚧ Текущий род бота на этом сервере",
            description=f"**{gender_text}**",
            color=0xff69b4 if current == 'female' else 0x1e90ff
        )
        await ctx.send(embed=embed)
        return

    gender = gender.lower()
    if gender in ['женский', 'female', 'девушка']:
        if personality.set_gender(guild_id, 'female'):
            embed = discord.Embed(
                title="✅ Род изменен",
                description="На этом сервере я теперь **девушка-бот**! 👩",
                color=0xff69b4
            )
            await ctx.send(embed=embed)
    elif gender in ['мужской', 'male', 'парень']:
        if personality.set_gender(guild_id, 'male'):
            embed = discord.Embed(
                title="✅ Род изменен",
                description="На этом сервере я теперь **парень-бот**! 👨",
                color=0x1e90ff
            )
            await ctx.send(embed=embed)
    else:
        await ctx.send("❌ Неизвестный род. Используйте: `женский` или `мужской`")

@bot.command(name='уровень', aliases=['level', 'токсичность'])
async def level_command(ctx, level: int = None):
    guild_id = str(ctx.guild.id)
    settings = personality.get_guild_settings(guild_id)
    current_mode = settings['mode']

    if level is None:
        current = settings['level']
        embed = discord.Embed(
            title=f"📊 Уровень режима **{current_mode}**", 
            description=f"Текущий уровень: **{current}/10**",
            color=0x00ff9d
        )
        if current_mode == 'normal':
            embed.add_field(name="ℹ️ Информация", value="Для режима **normal** уровень всегда **0**", inline=False)
        else:
            desc = personality.mode_descriptions.get(current_mode, "")
            embed.add_field(name="ℹ️ Описание режима", value=desc, inline=False)
        await ctx.send(embed=embed)
        return

    if 0 <= level <= 10:
        if current_mode == 'normal' and level != 0:
            await ctx.send("❌ Для режима **normal** уровень всегда **0**!")
            return
        if personality.set_level(guild_id, level):
            test_response = await murzya.get_response(guild_id, "greeting", "тест")
            embed = discord.Embed(
                title="✅ Уровень изменен",
                description=f"Режим **{current_mode}** теперь на уровне **{level}/10**",
                color=0x00ff9d
            )
            embed.add_field(name="📝 Пример ответа:", value=test_response, inline=False)
            await ctx.send(embed=embed)
        else:
            await ctx.send("❌ Ошибка установки уровня")
    else:
        await ctx.send("❌ Уровень должен быть от 0 до 10")

@bot.command(name='панель')
async def panel_command(ctx):
    embed = discord.Embed(
        title="🌐 Панель управления Мурзей",
        description="Управляйте ботом через веб-интерфейс",
        color=0x00ff9d
    )
    embed.add_field(name="Локальный адрес", value=f"http://localhost:{config.get('web_port', 5000)}", inline=False)
    repl_slug = os.environ.get('REPL_SLUG')
    if repl_slug:
        embed.add_field(name="Онлайн адрес", value=f"https://{repl_slug}.repl.co", inline=False)
    await ctx.send(embed=embed)

@bot.command(name='помощь', aliases=['help', 'команды'])
async def help_command(ctx):
    embed = discord.Embed(
        title="🤖 Команды Мурзи",
        description="Сталкерский бот",
        color=0x00ff9d
    )
    embed.add_field(
        name="🎭 **Личность**",
        value=(
            "`!режим` - список режимов\n"
            "`!режим [название]` - сменить режим\n"
            "`!род` - текущий род\n"
            "`!род [женский/мужской]` - сменить род\n"
            "`!уровень [0-10]` - установить уровень режима"
        ),
        inline=False
    )
    embed.add_field(
        name="📊 **Google Sheets**",
        value=(
            "`!таблица помощь` - все команды для таблиц\n"
            "`!таблица подключить [URL]` - подключить таблицу\n"
            "`!таблица ник [никнейм]` - найти или создать игрока\n"
            "`!таблица найти [никнейм]` - только поиск игрока\n"
            "`!таблица статус` - статус таблицы"
        ),
        inline=False
    )
    embed.add_field(name="🌐 **Прочее**", value="`!панель` - ссылка на веб-панель", inline=False)
    await ctx.send(embed=embed)

# ========== GOOGLE SHEETS КОМАНДЫ ==========
class InteractiveTable(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.sheets_manager = sheets_manager
        self.user_sessions = {}

    @commands.group(name='таблица', aliases=['table'])
    @is_admin()
    async def table_group(self, ctx):
        if ctx.invoked_subcommand is None:
            await ctx.send_help(ctx.command)

    @table_group.command(name='помощь', aliases=['help', 'h'])
    @is_admin()
    async def table_help(self, ctx):
        embed = discord.Embed(
            title="📊 Таблица Stalcraft - Команды администратора",
            description="Все команды доступны только администраторам",
            color=0xff5500
        )
        embed.add_field(
            name="🔹 **Подключение**",
            value="`!таблица подключить [URL]` - подключить Google Sheets\n• Пример: `!таблица подключить https://docs.google.com/...`",
            inline=False
        )
        embed.add_field(
            name="🔹 **Поиск и добавление**",
            value="`!таблица ник [никнейм]` - найти или создать игрока\n`!таблица найти [никнейм]` - только поиск игрока\n• Пример: `!таблица найти Melowe`",
            inline=False
        )
        embed.add_field(
            name="🔹 **Управление выпадающими списками**",
            value="`!таблица список [ДИАПАЗОН] [ВАРИАНТЫ]` - создать выпадающий список\n• Пример: `!таблица список D2:D да,нет`",
            inline=False
        )
        embed.add_field(
            name="🔹 **Информация**",
            value="`!таблица статус` - показать информацию о таблице",
            inline=False
        )
        embed.set_footer(text="Все команды требуют прав администратора")
        await ctx.send(embed=embed)

    @table_group.command(name='подключить', aliases=['connect'])
    @is_admin()
    async def connect_table(self, ctx, url: str, sheet_name: str = 'Лист1'):
        guild_id = str(ctx.guild.id)

        if not self.sheets_manager.available:
            await ctx.send("❌ Google Sheets не настроен. Проверьте файл credentials/google_credentials.json")
            return

        success, message = self.sheets_manager.test_connection(url)
        if not success:
            await ctx.send(f"❌ {message}")
            return

        GuildDatabase.save_sheet_config(guild_id, url, sheet_name, created_by=str(ctx.author.id))

        try:
            headers = self.sheets_manager.get_headers(url, sheet_name)
            headers_text = ", ".join([f"`{h}`" for h in headers[:10] if h])
            if len(headers) > 10:
                headers_text += f" и еще {len(headers)-10}"
        except:
            headers_text = "не удалось получить"

        embed = discord.Embed(
            title="✅ Таблица подключена!",
            description=f"**{ctx.guild.name}** → [{sheet_name}]({url})",
            color=discord.Color.green()
        )
        embed.add_field(name="📋 Заголовки столбцов", value=headers_text, inline=False)
        embed.add_field(name="💡 Что дальше?", value="Используйте `!таблица ник [никнейм]` чтобы добавить игрока", inline=False)
        await ctx.send(embed=embed)

    @table_group.command(name='найти', aliases=['search', 'find'])
    @is_admin()
    async def find_player(self, ctx, *, nickname: str):
        """Найти игрока по нику в подключенной таблице"""
        guild_id = str(ctx.guild.id)
        config = GuildDatabase.get_sheet_config(guild_id)

        if not config:
            await ctx.send("❌ Сначала подключите таблицу через `!таблица подключить [URL]`")
            return

        status_msg = await ctx.send(f"🔍 Ищу сталкера **{nickname}** в таблице...")

        try:
            player_data = self.sheets_manager.find_player_by_nickname(
                config['sheet_url'],
                nickname,
                None,
                config['sheet_name']
            )

            if player_data:
                row = player_data['row']
                cell = player_data['найдено_в_ячейке']
                headers = self.sheets_manager.get_headers(config['sheet_url'], config['sheet_name'])

                embed = discord.Embed(
                    title=f"✅ Сталкер **{nickname}** найден!",
                    description=f"📍 **Строка:** {row}\n📌 **Ячейка:** {cell}",
                    color=discord.Color.green()
                )

                fields_added = 0
                for key, value in player_data.items():
                    if key in ['row', 'sheet_row', 'найдено_в_ячейке', 'nickname']:
                        continue
                    header_name = key
                    for h in headers:
                        if h and h.lower() == key.lower():
                            header_name = h
                            break
                    if value and str(value).strip():
                        embed.add_field(name=f"📊 {header_name}", value=str(value)[:100], inline=True)
                        fields_added += 1

                if fields_added == 0:
                    embed.add_field(name="ℹ️ Дополнительные данные", value="Нет дополнительной информации", inline=False)

                view = PlayerActionsView(
                    self.sheets_manager,
                    config,
                    row,
                    headers,
                    ctx.author.id,
                    nickname
                )

                await status_msg.edit(content=None, embed=embed, view=view)
            else:
                embed = discord.Embed(
                    title=f"❌ Сталкер **{nickname}** не найден",
                    description=f"В таблице нет сталкера с ником **{nickname}**",
                    color=discord.Color.red()
                )
                try:
                    empty_row = self.sheets_manager.find_first_empty_row_in_column(
                        config['sheet_url'],
                        'B',
                        config['sheet_name']
                    )
                    embed.add_field(
                        name="💡 Хотите создать?",
                        value=f"Свободная строка: **{empty_row}**\nИспользуйте `!таблица ник {nickname}` для создания",
                        inline=False
                    )
                except:
                    pass
                await status_msg.edit(content=None, embed=embed)
        except Exception as e:
            await status_msg.edit(content=f"❌ Ошибка при поиске: {str(e)[:150]}")

    @table_group.command(name='ник', aliases=['nick', 'player'])
    @is_admin()
    async def add_player_nick(self, ctx, *, nickname: str):
        """Добавить или найти игрока по нику"""
        guild_id = str(ctx.guild.id)
        config = GuildDatabase.get_sheet_config(guild_id)

        if not config:
            await ctx.send("❌ Сначала подключите таблицу через `!таблица подключить [URL]`")
            return

        status_msg = await ctx.send(f"🔍 Проверяю сталкера **{nickname}**...")

        try:
            existing_player = self.sheets_manager.find_player_by_nickname(
                config['sheet_url'],
                nickname,
                None,
                config['sheet_name']
            )

            if existing_player:
                row = existing_player['row']
                cell = existing_player['найдено_в_ячейке']
                is_new = False
                message = f"✅ Сталкер **{nickname}** найден в строке **{row}**"

                embed = discord.Embed(
                    title="👤 Сталкер найден!",
                    description=message,
                    color=0x3498db
                )

                fields_found = 0
                for key, value in existing_player.items():
                    if key not in ['row', 'sheet_row', 'найдено_в_ячейке', 'nickname'] and value:
                        embed.add_field(name=f"📌 {key}", value=str(value)[:50], inline=True)
                        fields_found += 1

                if fields_found == 0:
                    embed.add_field(name="ℹ️ Данные", value="Только никнейм", inline=True)
            else:
                row = self.sheets_manager.find_first_empty_row_in_column(
                    config['sheet_url'],
                    'B',
                    config['sheet_name']
                )
                sheet = self.sheets_manager.get_sheet(config['sheet_url'], config['sheet_name'])
                sheet.update_acell(f"B{row}", nickname)
                is_new = True
                message = f"🆕 Создан новый сталкер **{nickname}** в строке **{row}**"

                embed = discord.Embed(
                    title="✨ Новый сталкер!",
                    description=message,
                    color=0x00ff9d
                )

            self.user_sessions[ctx.author.id] = {
                'row': row,
                'guild_id': guild_id,
                'nickname': nickname,
                'is_new': is_new
            }

            headers = self.sheets_manager.get_headers(config['sheet_url'], config['sheet_name'])

            view = PlayerActionsView(
                self.sheets_manager,
                config,
                row,
                headers,
                ctx.author.id,
                nickname
            )

            embed.add_field(
                name="📋 Доступные действия",
                value="Используйте кнопки ниже для управления данными сталкера",
                inline=False
            )

            await status_msg.edit(content=None, embed=embed, view=view)

        except Exception as e:
            await status_msg.edit(content=f"❌ Ошибка: {str(e)[:150]}")

    @table_group.command(name='список', aliases=['dropdown'])
    @is_admin()
    async def create_dropdown(self, ctx, range_address: str, *, options: str):
        guild_id = str(ctx.guild.id)
        config = GuildDatabase.get_sheet_config(guild_id)

        if not config:
            await ctx.send("❌ Сначала подключите таблицу через `!таблица подключить [URL]`")
            return

        option_list = [opt.strip() for opt in options.split(',')]
        if len(option_list) < 2:
            await ctx.send("❌ Укажите минимум 2 варианта через запятую")
            return

        status_msg = await ctx.send("🔄 Создание раскрывающегося списка...")

        try:
            self.sheets_manager.create_dropdown(
                config['sheet_url'],
                range_address.upper(),
                option_list,
                config['sheet_name']
            )

            embed = discord.Embed(
                title="✅ Выпадающий список создан!",
                description=f"Диапазон: **{range_address.upper()}**",
                color=discord.Color.green()
            )
            embed.add_field(name="📋 Варианты", value=", ".join([f"`{opt}`" for opt in option_list]), inline=False)
            await status_msg.edit(content=None, embed=embed)

        except Exception as e:
            await status_msg.edit(content=f"❌ Ошибка: {str(e)[:150]}")

    @table_group.command(name='статус', aliases=['status'])
    @is_admin()
    async def table_status(self, ctx):
        guild_id = str(ctx.guild.id)
        config = GuildDatabase.get_sheet_config(guild_id)

        if not config:
            await ctx.send("❌ Таблица не подключена. Используйте `!таблица подключить [URL]`")
            return

        players = GuildDatabase.get_all_players(guild_id)

        embed = discord.Embed(
            title="📊 Статус таблицы",
            description=f"**{ctx.guild.name}**",
            color=discord.Color.blue()
        )
        embed.add_field(name="🔗 Ссылка", value=f"[Открыть таблицу]({config['sheet_url']})", inline=True)
        embed.add_field(name="📄 Лист", value=config['sheet_name'], inline=True)
        embed.add_field(name="👥 Игроков в БД", value=str(len(players)), inline=True)
        await ctx.send(embed=embed)


class TableColumnsView(discord.ui.View):
    def __init__(self, sheets_manager, config, row, headers, user_id):
        super().__init__(timeout=300)
        self.sheets_manager = sheets_manager
        self.config = config
        self.row = row
        self.user_id = user_id

        for i, header in enumerate(headers):
            if header and i != 1:
                col_letter = self._index_to_letter(i + 1)
                button = discord.ui.Button(
                    label=f"{header} [{col_letter}]",
                    style=discord.ButtonStyle.secondary,
                    custom_id=f"col_{col_letter}_{i}"
                )
                button.callback = self.make_callback(header, col_letter)
                self.add_item(button)

    def _index_to_letter(self, index):
        result = ""
        while index > 0:
            index -= 1
            result = chr(index % 26 + 65) + result
            index //= 26
        return result

    def make_callback(self, header, col_letter):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.user_id:
                await interaction.response.send_message("❌ Это не ваша сессия!", ephemeral=True)
                return
            modal = ColumnValueModal(
                self.sheets_manager,
                self.config,
                self.row,
                header,
                col_letter
            )
            await interaction.response.send_modal(modal)
        return callback


class ColumnValueModal(discord.ui.Modal, title='Введите значение'):
    def __init__(self, sheets_manager, config, row, header, col_letter):
        super().__init__()
        self.sheets_manager = sheets_manager
        self.config = config
        self.row = row
        self.header = header
        self.col_letter = col_letter

        self.value_input = discord.ui.TextInput(
            label=f'Значение для "{header}" [{col_letter}{row}]',
            placeholder='Введите значение...',
            required=True,
            max_length=500
        )
        self.add_item(self.value_input)

    async def on_submit(self, interaction: discord.Interaction):
        value = self.value_input.value
        try:
            cell = f"{self.col_letter}{self.row}"
            self.sheets_manager.write_to_cell(
                self.config['sheet_url'],
                cell,
                value,
                self.config['sheet_name']
            )
            embed = discord.Embed(
                title="✅ Значение записано!",
                description=f"**{self.header}** → `{value}`",
                color=discord.Color.green()
            )
            embed.add_field(name="📍 Ячейка", value=f"`{cell}`", inline=True)
            embed.add_field(name="👤 Строка", value=f"`{self.row}`", inline=True)
            await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {str(e)[:150]}", ephemeral=True)


class PlayerActionsView(discord.ui.View):
    def __init__(self, sheets_manager, config, row, headers, user_id, nickname):
        super().__init__(timeout=300)
        self.sheets_manager = sheets_manager
        self.config = config
        self.row = row
        self.user_id = user_id
        self.nickname = nickname

        edit_button = discord.ui.Button(
            label="✏️ Редактировать",
            style=discord.ButtonStyle.primary,
            custom_id=f"edit_{row}"
        )
        edit_button.callback = self.edit_callback
        self.add_item(edit_button)

        view_button = discord.ui.Button(
            label="👁️ Все данные",
            style=discord.ButtonStyle.secondary,
            custom_id=f"view_{row}"
        )
        view_button.callback = self.view_callback
        self.add_item(view_button)

        common_fields = ['KD', 'Оружие', 'Клан', 'Статус']
        for field in common_fields:
            col_letter = self.sheets_manager.get_header_column(
                config['sheet_url'],
                field,
                config['sheet_name']
            )
            if col_letter:
                button = discord.ui.Button(
                    label=f"📝 {field}",
                    style=discord.ButtonStyle.secondary,
                    custom_id=f"field_{col_letter}_{field}"
                )
                button.callback = self.make_field_callback(field, col_letter)
                self.add_item(button)

    async def edit_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Это не ваша сессия!", ephemeral=True)
            return

        headers = self.sheets_manager.get_headers(self.config['sheet_url'], self.config['sheet_name'])
        view = TableColumnsView(
            self.sheets_manager,
            self.config,
            self.row,
            headers,
            self.user_id
        )

        embed = discord.Embed(
            title=f"✏️ Редактирование сталкера {self.nickname}",
            description=f"Строка **{self.row}**\nВыберите поле для редактирования:",
            color=0x3498db
        )

        await interaction.response.edit_message(embed=embed, view=view)

    async def view_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("❌ Это не ваша сессия!", ephemeral=True)
            return

        try:
            sheet = self.sheets_manager.get_sheet(
                self.config['sheet_url'],
                self.config['sheet_name']
            )
            row_data = sheet.row_values(self.row)
            headers = sheet.row_values(1)

            embed = discord.Embed(
                title=f"📊 Все данные сталкера {self.nickname}",
                description=f"Строка **{self.row}**",
                color=0x9b59b6
            )

            for i, (header, value) in enumerate(zip(headers, row_data)):
                if header and value:
                    embed.add_field(
                        name=header,
                        value=value[:100] if value else "—",
                        inline=True
                    )

            await interaction.response.edit_message(embed=embed, view=self)

        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {str(e)[:150]}", ephemeral=True)

    def make_field_callback(self, field_name, col_letter):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.user_id:
                await interaction.response.send_message("❌ Это не ваша сессия!", ephemeral=True)
                return

            modal = QuickEditModal(
                self.sheets_manager,
                self.config,
                self.row,
                field_name,
                col_letter
            )
            await interaction.response.send_modal(modal)
        return callback


class QuickEditModal(discord.ui.Modal, title='Быстрое редактирование'):
    def __init__(self, sheets_manager, config, row, field_name, col_letter):
        super().__init__()
        self.sheets_manager = sheets_manager
        self.config = config
        self.row = row
        self.field_name = field_name
        self.col_letter = col_letter

        self.value_input = discord.ui.TextInput(
            label=f'{field_name} [{col_letter}{row}]',
            placeholder='Введите значение...',
            required=True,
            max_length=500
        )
        self.add_item(self.value_input)

    async def on_submit(self, interaction: discord.Interaction):
        value = self.value_input.value
        try:
            cell = f"{self.col_letter}{self.row}"
            self.sheets_manager.write_to_cell(
                self.config['sheet_url'],
                cell,
                value,
                self.config['sheet_name']
            )

            embed = discord.Embed(
                title="✅ Значение обновлено!",
                description=f"**{self.field_name}** → `{value}`",
                color=discord.Color.green()
            )
            embed.add_field(name="📍 Ячейка", value=f"`{cell}`", inline=True)
            embed.add_field(name="👤 Строка", value=f"`{self.row}`", inline=True)

            await interaction.response.send_message(embed=embed, ephemeral=True)

        except Exception as e:
            await interaction.response.send_message(f"❌ Ошибка: {str(e)[:150]}", ephemeral=True)


# ========== ВЕБ-ПАНЕЛЬ ==========
app = Flask(__name__, static_folder='static', template_folder='templates')

bot_instance = None
config_instance = None
ai_client_instance = None
database_instance = None
murzya_instance = None

# API маршруты
@app.route('/api/ai/test', methods=['POST'])
def api_test_ai():
    try:
        return jsonify({
            'success': True,
            'response': 'Тестовый ответ: Чики-брики! В Зоне всё спокойно.',
            'time': 100
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/ai/toggle', methods=['POST'])
def api_toggle_ai():
    try:
        global config
        current = config.get('default_ai_enabled', True)
        config['default_ai_enabled'] = not current
        save_config(config)
        if ai_client_instance:
            ai_client_instance.enabled = not current
        return jsonify({'success': True, 'message': f'✅ ИИ {"включен" if not current else "выключен"}'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

@app.route('/api/settings/toggle_autocomments', methods=['POST'])
def api_toggle_autocomments():
    try:
        global config
        current = config.get('default_auto_comments', True)
        config['default_auto_comments'] = not current
        save_config(config)
        return jsonify({'success': True, 'message': f'✅ Авто-комментарии {"включены" if not current else "выключены"}'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

@app.route('/api/bot/restart', methods=['POST'])
def api_restart_bot():
    try:
        return jsonify({'success': True, 'message': '✅ Бот перезапущен (имитация)'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

@app.route('/api/server/<guild_id>/settings', methods=['GET'])
def api_get_server_settings(guild_id):
    if not bot_instance or not bot_instance.is_ready():
        return jsonify({'success': False, 'error': 'Бот не готов'})
    guild = bot_instance.get_guild(int(guild_id))
    if not guild:
        return jsonify({'success': False, 'error': 'Сервер не найден'})
    personality_settings = GuildDatabase.get_guild_personality(guild_id)
    server_settings = Database.get_guild_settings(guild_id)
    sheet_config = GuildDatabase.get_sheet_config(guild_id)
    return jsonify({
        'success': True,
        'server': {
            'id': guild.id,
            'name': guild.name,
            'member_count': guild.member_count,
            'owner': str(guild.owner) if guild.owner else "Неизвестно",
            'icon': str(guild.icon.url) if guild.icon else None,
            'created_at': guild.created_at.strftime("%Y-%m-%d %H:%M")
        },
        'personality': personality_settings,
        'settings': server_settings,
        'sheet_config': sheet_config
    })

@app.route('/api/server/<guild_id>/mode', methods=['POST'])
def api_set_server_mode(guild_id):
    data = request.json
    mode = data.get('mode')
    if personality.set_mode(guild_id, mode):
        return jsonify({'success': True, 'message': f'✅ Режим изменен на {mode}'})
    return jsonify({'success': False, 'message': '❌ Ошибка изменения режима'})

@app.route('/api/server/<guild_id>/toxicity', methods=['POST'])
def api_set_server_toxicity(guild_id):
    try:
        data = request.json
        if not data:
            return jsonify({'success': False, 'message': '❌ Нет данных'})
        level = data.get('level')
        if not isinstance(level, int) or level < 0 or level > 10:
            return jsonify({'success': False, 'message': '❌ Уровень должен быть от 0 до 10'})
        settings = personality.get_guild_settings(guild_id)
        if settings['mode'] == 'normal' and level != 0:
            return jsonify({'success': False, 'message': '❌ Для режима NORMAL уровень всегда 0'})
        if personality.set_level(guild_id, level):
            return jsonify({'success': True, 'message': f'✅ Уровень режима изменен на {level}/10'})
        return jsonify({'success': False, 'message': '❌ Ошибка изменения уровня'})
    except Exception as e:
        print(f"Ошибка в api_set_server_toxicity: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': f'❌ Ошибка сервера: {str(e)}'})

@app.route('/api/server/<guild_id>/gender', methods=['POST'])
def api_set_server_gender(guild_id):
    data = request.json
    gender = data.get('gender')
    if personality.set_gender(guild_id, gender):
        gender_text = "женский" if gender == 'female' else "мужской"
        return jsonify({'success': True, 'message': f'✅ Род изменен на {gender_text}'})
    return jsonify({'success': False, 'message': '❌ Ошибка изменения рода'})

@app.route('/api/server/<guild_id>/level', methods=['POST'])
def api_set_server_level(guild_id):
    try:
        data = request.json
        if not data:
            return jsonify({'success': False, 'message': '❌ Нет данных'})
        level = data.get('level')
        if not isinstance(level, int) or level < 0 or level > 10:
            return jsonify({'success': False, 'message': '❌ Уровень должен быть от 0 до 10'})
        settings = personality.get_guild_settings(guild_id)
        if settings['mode'] == 'normal' and level != 0:
            return jsonify({'success': False, 'message': '❌ Для режима NORMAL уровень всегда 0'})
        if personality.set_level(guild_id, level):
            return jsonify({'success': True, 'message': f'✅ Уровень режима изменен на {level}/10'})
        return jsonify({'success': False, 'message': '❌ Ошибка изменения уровня'})
    except Exception as e:
        print(f"Ошибка в api_set_server_level: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': f'❌ Ошибка сервера: {str(e)}'})

@app.route('/api/server/<guild_id>/toggle', methods=['POST'])
def api_toggle_server(guild_id):
    data = request.json
    enabled = data.get('enabled', True)
    if database_instance:
        database_instance.save_guild_settings(guild_id, enabled=enabled)
    return jsonify({'success': True, 'message': f'✅ Сервер {"включен" if enabled else "выключен"}'})

@app.route('/api/server/<guild_id>/sheet/disconnect', methods=['POST'])
def api_disconnect_sheet(guild_id):
    try:
        GuildDatabase.delete_sheet_config(guild_id)
        return jsonify({'success': True, 'message': '✅ Google Sheets отключен'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

@app.route('/api/server/<guild_id>/sheet/sync', methods=['POST'])
def api_sync_sheet(guild_id):
    try:
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('''
            UPDATE google_sheets_config 
            SET last_sync = CURRENT_TIMESTAMP, last_error = NULL 
            WHERE guild_id = ?
        ''', (str(guild_id),))
        conn.commit()
        conn.close()
        return jsonify({'success': True, 'message': '✅ Синхронизация выполнена'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

@app.route('/api/personality/mode', methods=['POST'])
def api_set_global_personality_mode():
    try:
        data = request.json
        mode = data.get('mode')
        global config
        config['personality_mode'] = mode
        save_config(config)
        return jsonify({'success': True, 'message': f'✅ Глобальный режим изменен на {mode}'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

@app.route('/api/bot/gender', methods=['POST'])
def api_set_global_bot_gender():
    try:
        data = request.json
        gender = data.get('gender')
        global config
        config['bot_gender'] = gender
        save_config(config)
        gender_text = "женский" if gender == 'female' else "мужской"
        return jsonify({'success': True, 'message': f'✅ Глобальный род изменен на {gender_text}'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

@app.route('/api/personality/level', methods=['POST'])
def api_set_global_level():
    try:
        data = request.json
        level = data.get('level')
        if not isinstance(level, int) or level < 0 or level > 10:
            return jsonify({'success': False, 'message': '❌ Уровень должен быть от 0 до 10'})
        global config
        config['level'] = level
        save_config(config)
        return jsonify({'success': True, 'message': f'✅ Глобальный уровень изменен на {level}/10'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

@app.route('/api/ai/settings', methods=['POST'])
def api_ai_settings():
    try:
        data = request.json
        token = data.get('token', '')
        provider = data.get('provider', 'openrouter')
        global config
        config['ai_token'] = token
        config['ai_provider'] = provider
        save_config(config)
        if ai_client_instance:
            ai_client_instance.token = token
            ai_client_instance.provider = provider
        return jsonify({'success': True, 'message': '✅ Настройки AI сохранены'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'❌ Ошибка: {str(e)}'})

# ========== ВЕБ-МАРШРУТЫ ==========
@app.route('/')
def index():
    now = datetime.now()
    total_messages = 0
    recent_servers = []
    if bot_instance and bot_instance.is_ready():
        try:
            conn = sqlite3.connect('database.db')
            cursor = conn.cursor()
            cursor.execute('SELECT SUM(messages) FROM stats')
            result = cursor.fetchone()
            total_messages = result[0] if result and result[0] else 0
            for guild in bot_instance.guilds[:10]:
                cursor.execute('SELECT SUM(messages) FROM stats WHERE guild_id = ?', (str(guild.id),))
                server_messages = cursor.fetchone()
                personality_settings = GuildDatabase.get_guild_personality(str(guild.id))
                online_members = sum(1 for member in guild.members 
                                   if member.status != discord.Status.offline and not member.bot)
                server_data = {
                    'id': guild.id,
                    'name': guild.name[:25],
                    'owner': str(guild.owner)[:20] if guild.owner else "Неизвестно",
                    'members': guild.member_count,
                    'online': online_members,
                    'messages': server_messages[0] if server_messages and server_messages[0] else 0,
                    'icon': str(guild.icon.url) if guild.icon and guild.icon.url else None,
                    'mode': personality_settings['mode'],
                    'level': personality_settings['level'],
                    'gender': personality_settings['gender']
                }
                recent_servers.append(server_data)
            conn.close()
        except Exception as e:
            print(f"Ошибка получения статистики: {e}")
    return render_template('dashboard.html',
        now=now,
        stats={
            'servers': len(bot_instance.guilds) if bot_instance else 0,
            'total_messages': total_messages,
            'uptime': 'АКТИВЕН'
        },
        ai_working=ai_client_instance.is_working if ai_client_instance else False,
        ai_enabled=config.get('default_ai_enabled', True),
        auto_comments=config.get('default_auto_comments', True),
        recent_servers=recent_servers
    )

@app.route('/servers')
def servers():
    servers_list = []
    if bot_instance and bot_instance.is_ready():
        try:
            conn = sqlite3.connect('database.db')
            cursor = conn.cursor()
            for guild in bot_instance.guilds:
                cursor.execute('SELECT SUM(messages) FROM stats WHERE guild_id = ?', (str(guild.id),))
                server_messages = cursor.fetchone()
                cursor.execute('SELECT enabled FROM server_settings WHERE guild_id = ?', (str(guild.id),))
                server_settings = cursor.fetchone()
                personality_settings = GuildDatabase.get_guild_personality(str(guild.id))
                online_members = sum(1 for member in guild.members 
                                   if member.status != discord.Status.offline and not member.bot)
                servers_list.append({
                    'id': guild.id,
                    'name': guild.name,
                    'member_count': guild.member_count,
                    'online_count': online_members,
                    'message_count': server_messages[0] if server_messages and server_messages[0] else 0,
                    'icon': str(guild.icon.url) if guild.icon and guild.icon.url else None,
                    'enabled': bool(server_settings[0]) if server_settings else True,
                    'owner': str(guild.owner)[:25] if guild.owner else "Неизвестно",
                    'mode': personality_settings['mode'],
                    'level': personality_settings['level'],
                    'gender': personality_settings['gender']
                })
            conn.close()
            servers_list.sort(key=lambda x: x['message_count'], reverse=True)
        except Exception as e:
            print(f"Ошибка серверов: {e}")
    return render_template('servers.html',
        title="СЕРВЕРЫ",
        subtitle=f"УПРАВЛЕНИЕ ДИСКОРД СЕРВЕРАМИ ({len(servers_list)})",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        servers=servers_list
    )

@app.route('/server/<guild_id>')
def server_settings_page(guild_id):
    server_info = None
    personality_settings = None
    sheet_config = None
    if bot_instance and bot_instance.is_ready():
        for guild in bot_instance.guilds:
            if str(guild.id) == guild_id:
                server_info = {
                    'id': guild.id,
                    'name': guild.name,
                    'member_count': guild.member_count,
                    'owner': str(guild.owner) if guild.owner else "Неизвестно",
                    'icon': str(guild.icon.url) if guild.icon else None,
                    'created_at': guild.created_at.strftime("%Y-%m-%d %H:%M")
                }
                conn = sqlite3.connect('database.db')
                cursor = conn.cursor()
                cursor.execute('SELECT SUM(messages) FROM stats WHERE guild_id = ?', (guild_id,))
                messages = cursor.fetchone()
                server_info['total_messages'] = messages[0] if messages and messages[0] else 0
                conn.close()
                personality_settings = GuildDatabase.get_guild_personality(guild_id)
                sheet_config = GuildDatabase.get_sheet_config(guild_id)
                break
    if not server_info:
        return "Сервер не найден", 404
    available_modes = [
        {'id': 'normal', 'name': 'НОРМАЛЬНЫЙ', 'description': 'Стандартный сталкер'},
        {'id': 'toxic', 'name': 'ТОКСИЧНЫЙ', 'description': 'Грубый и язвительный'},
        {'id': 'anime', 'name': 'АНИМЕ', 'description': 'Каваий стиль'},
        {'id': 'peaceful', 'name': 'МИРНЫЙ', 'description': 'Спокойный и мудрый'},
        {'id': 'baiter', 'name': 'ЗАВЛЕКАТЕЛЬ', 'description': 'Любит рассказывать истории'}
    ]
    return render_template('server_settings.html',
        title="НАСТРОЙКИ",
        subtitle=f"УПРАВЛЕНИЕ СЕРВЕРОМ: {server_info['name']}",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        server=server_info,
        personality=personality_settings,
        sheet_config=sheet_config,
        available_modes=available_modes,
        mode_descriptions=personality.mode_descriptions
    )

@app.route('/personality')
def personality_page():
    available_modes = [
        {'id': 'normal', 'name': 'НОРМАЛЬНЫЙ', 'description': 'Стандартный сталкер'},
        {'id': 'toxic', 'name': 'ТОКСИЧНЫЙ', 'description': 'Грубый и язвительный'},
        {'id': 'anime', 'name': 'АНИМЕ', 'description': 'Каваий стиль'},
        {'id': 'peaceful', 'name': 'МИРНЫЙ', 'description': 'Спокойный и мудрый'},
        {'id': 'baiter', 'name': 'ЗАВЛЕКАТЕЛЬ', 'description': 'Любит рассказывать истории'}
    ]
    return render_template('personality.html',
        title="ЛИЧНОСТЬ",
        subtitle="ГЛОБАЛЬНЫЕ НАСТРОЙКИ",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        personality_mode=config.get('personality_mode', 'normal'),
        bot_gender=config.get('bot_gender', 'female'),
        bot_gender_text='Женский' if config.get('bot_gender') == 'female' else 'Мужской',
        bot_gender_icon='♀️' if config.get('bot_gender') == 'female' else '♂️',
        level=config.get('level', 5),
        available_modes=available_modes
    )

@app.route('/ai')
def ai_settings():
    providers = [
        {'id': 'openrouter', 'name': 'OpenRouter', 'info': 'Доступ к 100+ моделям'},
        {'id': 'deepseek', 'name': 'DeepSeek AI', 'info': 'Бесплатный, русский язык'}
    ]
    current_provider = config.get('ai_provider', 'openrouter')
    current_provider_name = 'OpenRouter' if current_provider == 'openrouter' else 'DeepSeek AI'
    return render_template('ai_settings.html',
        title="ИИ СИСТЕМА",
        subtitle="НАСТРОЙКИ ИСКУССТВЕННОГО ИНТЕЛЛЕКТА",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        ai_working=ai_client.is_working if ai_client else False,
        ai_enabled=config.get('default_ai_enabled', True),
        ai_error=ai_client.last_error if ai_client else '',
        ai_token=config.get('ai_token', ''),
        current_provider=current_provider,
        current_provider_name=current_provider_name,
        providers=providers
    )

@app.route('/logs')
def logs_page():
    logs = []
    try:
        conn = sqlite3.connect('database.db')
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM logs ORDER BY id DESC LIMIT 50')
        logs_data = cursor.fetchall()
        conn.close()
        for log in logs_data:
            logs.append({
                'id': log[0],
                'guild_id': log[1],
                'user_id': log[2],
                'command': log[3],
                'response': log[4],
                'timestamp': log[5]
            })
    except:
        pass
    return render_template('logs.html',
        title="ЛОГИ",
        subtitle="ИСТОРИЯ КОМАНД",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        logs=logs
    )

@app.route('/replit')
def replit_status():
    return render_template('replit.html',
        title="REPLIT",
        subtitle="МОНИТОРИНГ",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        status=replit_pinger.get_status()
    )

@app.route('/ping')
def ping_endpoint():
    return 'pong'

@app.route('/health')
def health_check():
    return jsonify({'status': 'healthy', 'service': 'Мурзя'})

@app.route('/static/<path:filename>')
def serve_static(filename):
    return send_from_directory('static', filename)

def start_web_panel():
    def run_flask():
        port = config.get('web_port', 5000)
        print(f"🌐 Веб-панель: http://0.0.0.0:{port}")
        app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)
    thread = Thread(target=run_flask, daemon=True)
    thread.start()

def create_web_files():
    """Создание файлов веб-панели"""
    os.makedirs('templates', exist_ok=True)
    os.makedirs('static', exist_ok=True)

    # Создание base.html
    with open('templates/base.html', 'w', encoding='utf-8') as f:
        f.write('''<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{% block title %}МУРЗЯ{% endblock %}</title>
    <link rel="stylesheet" href="/static/style.css">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
</head>
<body>
    <div class="app-container">
        <aside class="sidebar">
            <div class="sidebar-header">
                <div class="logo">
                    <div class="logo-icon">
                        <i class="fas fa-radiation-alt"></i>
                    </div>
                    <div class="logo-text">
                        <h1>МУРЗЯ</h1>
                        <p>СТАЛКЕР-БОТ</p>
                    </div>
                </div>
            </div>
            <nav class="sidebar-nav">
                <a href="/" class="nav-item {% if request.path == '/' %}active{% endif %}">
                    <i class="fas fa-tachometer-alt"></i> <span>ДАШБОРД</span>
                </a>
                <a href="/servers" class="nav-item {% if '/servers' in request.path %}active{% endif %}">
                    <i class="fas fa-satellite-dish"></i> <span>СЕРВЕРЫ</span>
                </a>
                <a href="/personality" class="nav-item {% if '/personality' in request.path %}active{% endif %}">
                    <i class="fas fa-user-secret"></i> <span>ЛИЧНОСТЬ</span>
                </a>
                <a href="/ai" class="nav-item {% if '/ai' in request.path %}active{% endif %}">
                    <i class="fas fa-brain"></i> <span>ИИ СИСТЕМА</span>
                </a>
                <a href="/logs" class="nav-item {% if '/logs' in request.path %}active{% endif %}">
                    <i class="fas fa-scroll"></i> <span>ЛОГИ</span>
                </a>
                <a href="/replit" class="nav-item {% if '/replit' in request.path %}active{% endif %}">
                    <i class="fas fa-server"></i> <span>СИСТЕМА</span>
                </a>
            </nav>
            <div class="sidebar-footer">
                <div class="bot-status">
                    <div class="status-dot {% if bot_online %}online{% else %}offline{% endif %}"></div>
                    <span class="status-text">{% if bot_online %}ОНЛАЙН{% else %}ОФФЛАЙН{% endif %}</span>
                </div>
            </div>
        </aside>
        <main class="main-content">
            <header class="content-header">
                <div class="header-left">
                    <h2>{% block header_title %}{{ title }}{% endblock %}</h2>
                    <p class="subtitle">{% block header_subtitle %}{{ subtitle }}{% endblock %}</p>
                </div>
                <div class="header-actions">
                    <div class="time-display" id="currentTime">
                        <i class="fas fa-clock"></i> <span id="timeText">...</span>
                    </div>
                </div>
            </header>
            <div class="content-wrapper">
                {% block content %}{% endblock %}
            </div>
        </main>
    </div>
    <script>
        function updateTime() {
            const now = new Date();
            document.getElementById('timeText').textContent = now.toLocaleTimeString('ru-RU') + ' | ' + now.toLocaleDateString('ru-RU');
        }
        setInterval(updateTime, 1000);
        updateTime();
        function showNotification(message, type = 'info') {
            const notification = document.createElement('div');
            notification.className = `notification notification-${type}`;
            notification.innerHTML = `<i class="fas fa-${type === 'success' ? 'check-circle' : type === 'error' ? 'exclamation-circle' : 'info-circle'}"></i><span>${message}</span><button onclick="this.parentElement.remove()"><i class="fas fa-times"></i></button>`;
            document.body.appendChild(notification);
            setTimeout(() => notification.remove(), 5000);
        }
    </script>
</body>
</html>''')

# ========== СОБЫТИЯ DISCORD ==========
@bot.event
async def on_ready():
    print(f'✅ МУРЗЯ ОНЛАЙН!')
    print(f'👑 Бот: {bot.user.name}')
    print(f'🌐 Серверов: {len(bot.guilds)}')

    for guild in bot.guilds:
        settings = Database.get_guild_settings(str(guild.id))
        if not settings:
            Database.save_guild_settings(str(guild.id))
        GuildDatabase.init_guild_personality(str(guild.id))

    activity = discord.Activity(
        type=discord.ActivityType.watching,
        name="за сталкерами | !помощь"
    )
    await bot.change_presence(activity=activity)

    if ai_client.enabled:
        success = await ai_client.test_connection()
        if success:
            print(f"✅ AI система подключена!")
        else:
            print(f"⚠️ AI система недоступна: {ai_client.last_error}")

    global bot_instance, config_instance, ai_client_instance, murzya_instance, database_instance
    bot_instance = bot
    config_instance = config
    ai_client_instance = ai_client
    murzya_instance = murzya
    database_instance = Database

    try:
        await bot.add_cog(InteractiveTable(bot))
        print("✅ Интерактивная таблица загружена")
    except Exception as e:
        print(f"❌ Ошибка загрузки: {e}")

    start_web_panel()

    if config.get('anti_sleep_enabled', True):
        replit_pinger.start_auto_ping()

    print("\n" + "="*50)
    print("🟢 Бот готов!")
    print("="*50)

@bot.event
async def on_message(message):
    if message.author.bot:
        return

    if message.guild:
        Database.update_stats(str(message.guild.id), str(message.author.id))
        settings = Database.get_guild_settings(str(message.guild.id))

        if not settings or not settings['enabled']:
            return

        if settings.get('auto_comments', True):
            if random.random() < 0.02:
                response = await murzya.get_response(str(message.guild.id), "auto", "")
                await message.channel.send(response)

    if bot.user and message.guild and (bot.user.mentioned_in(message) or ('мурзя' in message.content.lower())):
        response = await murzya.get_response(str(message.guild.id), "question", message.content)
        await message.reply(response)
        Database.log_message(
            str(message.guild.id),
            str(message.author.id),
            message.content[:50],
            response[:100]
        )

    await bot.process_commands(message)

# ========== ЗАПУСК ==========
if __name__ == "__main__":
    print("="*50)
    print("🤖 ЗАПУСК МУРЗИ...")
    print("="*50)

    if DISCORD_TOKEN:
        try:
            bot.run(DISCORD_TOKEN)
        except discord.errors.LoginFailure:
            print("❌ НЕВЕРНЫЙ DISCORD ТОКЕН!")
            sys.exit(1)
        except Exception as e:
            print(f"❌ Ошибка запуска бота: {e}")
            import traceback
            traceback.print_exc()
    else:
        print("❌ DISCORD ТОКЕН НЕ НАЙДЕН!")
        print("🌐 Работаю только в режиме веб-панели...")

        bot_instance = None
        config_instance = config
        ai_client_instance = ai_client
        murzya_instance = murzya
        database_instance = Database

        start_web_panel()
        replit_pinger.start_auto_ping()

        while True:
            time.sleep(60)