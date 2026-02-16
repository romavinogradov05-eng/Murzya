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
from typing import Optional, List
import sys
import threading
import requests
from flask import Flask, request, render_template, jsonify, redirect, url_for, send_from_directory
from threading import Thread
from datetime import datetime, timedelta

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
        self.urls = []
        if self.repl_slug:
            self.urls = [
                f"https://{self.repl_slug}.repl.co",
                f"https://{self.repl_slug}.repl.co/ping",
                f"https://{self.repl_slug}.repl.co/health"
            ]

    def ping_self(self):
        if not self.is_replit or not self.urls:
            return False, "Not running on Replit"

        success_urls = []
        fail_urls = []

        for url in self.urls:
            try:
                start_time = time.time()
                response = requests.get(url, timeout=15)
                response_time = int((time.time() - start_time) * 1000)

                if response.status_code == 200:
                    success_urls.append(f"{url} ({response_time}ms)")
                else:
                    fail_urls.append(f"{url} - код {response.status_code}")

            except Exception as e:
                fail_urls.append(f"{url} - ошибка: {str(e)[:50]}")

        self.ping_count += 1

        if fail_urls:
            self.fail_count += 1
            return False, ", ".join(fail_urls)
        else:
            self.fail_count = 0
            return True, ", ".join(success_urls)

    def start_auto_ping(self, interval_minutes=4):
        def ping_loop():
            print(f"✅ Автопигнер запущен. Интервал: {interval_minutes} минуты")
            while True:
                try:
                    current_time = datetime.now().strftime("%H:%M:%S")
                    print(f"\n[{current_time}] 🔄 Пинг #{self.ping_count + 1}...")
                    success, message = self.ping_self()
                    if success:
                        print(f"✅ Успех: {message}")
                        self.last_status = "online"
                    else:
                        print(f"⚠️ Проблема: {message}")
                        self.last_status = "problem"
                except Exception as e:
                    print(f"❌ Ошибка в пингере: {e}")
                time.sleep(interval_minutes * 60)

        thread = threading.Thread(target=ping_loop, daemon=True)
        thread.start()
        return thread

    def get_status(self):
        return {
            "is_replit": self.is_replit,
            "repl_slug": self.repl_slug,
            "ping_count": self.ping_count,
            "fail_count": self.fail_count,
            "last_status": self.last_status,
            "uptime": self.get_uptime()
        }

    def get_uptime(self):
        uptime = time.time() - self.start_time
        hours = int(uptime // 3600)
        minutes = int((uptime % 3600) // 60)
        return f"{hours}ч {minutes}м"

replit_pinger = ReplitSelfPinger()

# ========== БАЗА ДАННЫХ ==========
def init_database():
    conn = sqlite3.connect('database.db')
    cursor = conn.cursor()

    cursor.execute('''
    CREATE TABLE IF NOT EXISTS server_settings (
        guild_id TEXT PRIMARY KEY,
        enabled BOOLEAN DEFAULT 1,
        auto_comments BOOLEAN DEFAULT 1,
        allowed_channels TEXT,
        allowed_roles TEXT,
        ignored_channels TEXT,
        ai_enabled BOOLEAN DEFAULT 1,
        command_prefix TEXT DEFAULT '!',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')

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

    conn.commit()
    conn.close()
    print("✅ База данных инициализирована")

init_database()

# ========== КОНФИГУРАЦИЯ ==========
CONFIG_FILE = 'config.json'

def load_config():
    discord_token = os.environ.get('DISCORD_TOKEN')
    ai_token = os.environ.get('AI_TOKEN')

    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"Ошибка загрузки конфига: {e}")

    return {
        "discord_token": discord_token or "",
        "ai_token": ai_token or "",
        "bot_name": "Мурзя",
        "default_auto_comments": True,
        "default_ai_enabled": True,
        "ai_provider": "deepseek",
        "web_port": 5000,
        "theme": "stalker",
        "admin_password": "stalker123",
        "webhook_url": "",
        "enable_web_logs": False,
        "personality_mode": "normal",
        "toxicity_level": 5,
        "bot_gender": "female",
        "anti_sleep_enabled": True
    }

def save_config(config_data):
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(config_data, f, indent=2, ensure_ascii=False)

config = load_config()

# ========== ДЛЯ РАБОТЫ С БАЗОЙ ==========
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
            settings.get('enabled', True),
            settings.get('auto_comments', True),
            json.dumps(settings.get('allowed_channels', [])),
            json.dumps(settings.get('allowed_roles', [])),
            json.dumps(settings.get('ignored_channels', [])),
            settings.get('ai_enabled', True),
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
        ''', (str(guild_id), str(user_id), command, response))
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

# ========== AI КЛИЕНТ ==========
class AIClient:
    def __init__(self):
        self.token = config.get('ai_token', '')
        self.provider = config.get('ai_provider', 'openrouter')
        self.enabled = config.get('ai_enabled', True)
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

# ========== МЕНЕДЖЕР ЛИЧНОСТИ ==========
class PersonalityManager:
    def __init__(self):
        self.modes = {
            'normal': self.get_normal_responses,
            'toxic': self.get_toxic_responses,
            'anime': self.get_anime_responses,
            'peaceful': self.get_peaceful_responses,
            'baiter': self.get_baiter_responses
        }
        self.current_mode = config.get('personality_mode', 'normal')
        self.toxicity_level = config.get('toxicity_level', 5)
        self.gender = config.get('bot_gender', 'female')

    def set_mode(self, mode):
        if mode in self.modes:
            self.current_mode = mode
            config['personality_mode'] = mode
            save_config(config)
            return True
        return False

    def set_toxicity(self, level):
        if 1 <= level <= 10:
            self.toxicity_level = level
            config['toxicity_level'] = level
            save_config(config)
            return True
        return False

    def set_gender(self, gender):
        if gender in ['female', 'male']:
            self.gender = gender
            config['bot_gender'] = gender
            save_config(config)
            return True
        return False

    def get_response(self, category, user_input=""):
        if self.current_mode in self.modes:
            response_func = self.modes[self.current_mode]
            return response_func(category)
        return self.get_normal_responses(category)

    def get_normal_responses(self, category):
        responses = {
            'greeting': ["Привет, сталкер!", "Здравствуй в Зоне!"],
            'question': ["Интересный вопрос.", "Спроси у бывалых."],
            'auto': ["Тишина в Зоне...", "Слушаю ваши истории."]
        }
        return random.choice(responses.get(category, ['...']))

    def get_toxic_responses(self, category):
        responses = {
            'greeting': ["О, новый мясо!", "Чего приперся, урод?"],
            'question': ["Серьезно? Ты это спрашиваешь?", "Мозги включи!"],
            'auto': ["Здесь тихо... слишком тихо.", "Кто-то тут тупой?"]
        }
        return random.choice(responses.get(category, ['...']))

    def get_anime_responses(self, category):
        responses = {
            'greeting': ["Коничива, сенпай!", "Ирассаай!"],
            'question': ["Нано-нано...", "Хм-м..."],
            'auto': ["Каваий день!", "Мурзя-тян наблюдает!"]
        }
        return random.choice(responses.get(category, ['...']))

    def get_peaceful_responses(self, category):
        responses = {
            'greeting': ["Мир вашему дому.", "Да пребудет гармония."],
            'question': ["Каждый вопрос - шаг к мудрости.", "Истина внутри нас."],
            'auto': ["Тишина наполняет пространство...", "Слушаю гармонию вселенной."]
        }
        return random.choice(responses.get(category, ['...']))

    def get_baiter_responses(self, category):
        responses = {
            'greeting': ["О, привет! Кстати...", "Здарова! А вот интересный факт..."],
            'question': ["Хороший вопрос! Но сначала...", "Отвечу, но сперва..."],
            'auto': ["Так, о чем это я...", "Кстати, не перебивай!"]
        }
        return random.choice(responses.get(category, ['...']))

personality = PersonalityManager()

# ========== МУРЗЯ С ЛИЧНОСТЯМИ ==========
class MURZYA:
    def __init__(self):
        self.gender = config.get('bot_gender', 'female')
        self.update_prefixes()

    def set_mode(self, mode):
        return personality.set_mode(mode)

    def set_gender(self, gender):
        if personality.set_gender(gender):
            self.gender = gender
            self.update_prefixes()
            return True
        return False

    def set_toxicity(self, level):
        return personality.set_toxicity(level)

    def update_prefixes(self):
        if self.gender == 'female':
            self.prefixes = {
                'normal': ["Мурзя: ", "Сталкер: ", "Зона: "],
                'toxic': ["⚡: ", "💀: ", "😒: "],
                'anime': ["🌸: ", "✨: ", "🎀: "],
                'peaceful': ["☮️: ", "🕊️: ", "🧘: "],
                'baiter': ["🗣️: ", "💭: ", "👂: "]
            }
        else:
            self.prefixes = {
                'normal': ["Мурзя: ", "Сталкер: ", "Зона: "],
                'toxic': ["⚡: ", "💀: ", "😒: "],
                'anime': ["🌸: ", "✨: ", "🎀: "],
                'peaceful': ["☮️: ", "🕊️: ", "🧘: "],
                'baiter': ["🗣️: ", "💭: ", "👂: "]
            }

    async def get_response(self, message_type, user_input=""):
        if personality.current_mode == 'toxic' and personality.toxicity_level >= 5:
            rude_chance = personality.toxicity_level / 15.0
            if random.random() < rude_chance:
                response = personality.get_response('response', user_input)
                prefix = random.choice(["😒 ", "💀 ", "⚡ "])
                return f"{prefix}{response}"

        if ai_client.enabled and ai_client.is_working:
            try:
                if personality.current_mode == 'toxic':
                    prompt = f"Токсичный ответ (уровень {personality.toxicity_level}/10): {user_input}"
                else:
                    prompt = user_input
                response = await ai_client.generate_response(prompt)
                if response:
                    prefixes = self.prefixes.get(personality.current_mode, self.prefixes['normal'])
                    prefix = random.choice(prefixes)
                    return f"{prefix}{response}"
            except:
                pass

        response = personality.get_response(message_type, user_input)
        prefixes = self.prefixes.get(personality.current_mode, self.prefixes['normal'])
        prefix = random.choice(prefixes)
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
intents.presences = True

bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)

# ========== FLASK ВЕБ-ПАНЕЛЬ ==========
app = Flask(__name__, static_folder='static', template_folder='templates')

# Глобальные переменные для Flask
bot_instance = None
config_instance = None
ai_client_instance = None
murzya_instance = None
database_instance = None

@app.route('/')
def index():
    total_messages = 0
    recent_servers = []

    if bot_instance and bot_instance.is_ready():
        try:
            conn = sqlite3.connect('database.db')
            cursor = conn.cursor()
            cursor.execute('SELECT SUM(messages) FROM stats')
            result = cursor.fetchone()
            total_messages = result[0] if result and result[0] else 0
            conn.close()

            for guild in list(bot_instance.guilds)[:5]:
                conn = sqlite3.connect('database.db')
                cursor = conn.cursor()
                cursor.execute('SELECT SUM(messages) FROM stats WHERE guild_id = ?', (str(guild.id),))
                server_messages = cursor.fetchone()
                conn.close()

                recent_servers.append({
                    'id': guild.id,
                    'name': guild.name,
                    'owner': str(guild.owner),
                    'members': guild.member_count,
                    'messages': server_messages[0] if server_messages and server_messages[0] else 0,
                    'icon': str(guild.icon.url) if guild.icon else None,
                    'enabled': True
                })
        except Exception as e:
            print(f"Ошибка статистики: {e}")

    return render_template('dashboard.html',
        title="ДАШБОРД",
        subtitle="СТАЛКЕРСКИЙ КОНТРОЛЬНЫЙ ТЕРМИНАЛ",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        stats={
            'servers': len(bot_instance.guilds) if bot_instance else 0,
            'total_messages': total_messages,
            'uptime': 'АКТИВЕН'
        },
        ai_working=ai_client_instance.is_working if ai_client_instance else False,
        ai_enabled=config_instance.get('ai_enabled', True) if config_instance else True,
        auto_comments=config_instance.get('default_auto_comments', True) if config_instance else True,
        recent_servers=recent_servers,
        personality_mode=config_instance.get('personality_mode', 'normal') if config_instance else 'normal',
        toxicity_level=config_instance.get('toxicity_level', 5) if config_instance else 5,
        bot_gender=config_instance.get('bot_gender', 'female') if config_instance else 'female',
        bot_gender_text='Женский' if config_instance.get('bot_gender') == 'female' else 'Мужской',
        bot_gender_icon='♀️' if config_instance.get('bot_gender') == 'female' else '♂️'
    )

@app.route('/servers')
def servers():
    servers_list = []
    if bot_instance and bot_instance.is_ready():
        try:
            for guild in bot_instance.guilds:
                conn = sqlite3.connect('database.db')
                cursor = conn.cursor()
                cursor.execute('SELECT SUM(messages) FROM stats WHERE guild_id = ?', (str(guild.id),))
                server_messages = cursor.fetchone()
                conn.close()

                servers_list.append({
                    'id': guild.id,
                    'name': guild.name,
                    'member_count': guild.member_count,
                    'message_count': server_messages[0] if server_messages and server_messages[0] else 0,
                    'icon': str(guild.icon.url) if guild.icon else None,
                    'enabled': True
                })
        except Exception as e:
            print(f"Ошибка серверов: {e}")

    return render_template('servers.html',
        title="СЕРВЕРЫ",
        subtitle="УПРАВЛЕНИЕ ДИСКОРД СЕРВЕРАМИ",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        servers=servers_list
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
        subtitle="НАСТРОЙКА ПОВЕДЕНИЯ БОТА",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        personality_mode=config_instance.get('personality_mode', 'normal') if config_instance else 'normal',
        bot_gender=config_instance.get('bot_gender', 'female') if config_instance else 'female',
        bot_gender_text='Женский' if config_instance.get('bot_gender') == 'female' else 'Мужской',
        bot_gender_icon='♀️' if config_instance.get('bot_gender') == 'female' else '♂️',
        toxicity_level=config_instance.get('toxicity_level', 5) if config_instance else 5,
        available_modes=available_modes
    )

@app.route('/ai')
def ai_settings():
    providers = [
        {'id': 'openrouter', 'name': 'OpenRouter', 'info': 'Доступ к 100+ моделям'},
        {'id': 'deepseek', 'name': 'DeepSeek AI', 'info': 'Бесплатный, русский язык'}
    ]

    current_provider = config_instance.get('ai_provider', 'openrouter') if config_instance else 'openrouter'
    current_provider_name = 'OpenRouter' if current_provider == 'openrouter' else 'DeepSeek AI'

    return render_template('ai_settings.html',
        title="ИИ СИСТЕМА",
        subtitle="НАСТРОЙКИ ИСКУССТВЕННОГО ИНТЕЛЛЕКТА",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        ai_working=ai_client_instance.is_working if ai_client_instance else False,
        ai_enabled=config_instance.get('ai_enabled', True) if config_instance else True,
        ai_error=ai_client_instance.last_error if ai_client_instance else '',
        ai_token=config_instance.get('ai_token', '') if config_instance else '',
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
        subtitle="ИСТОРИЯ КОМАНД И ОТВЕТОВ",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        logs=logs
    )

@app.route('/replit')
def replit_status():
    return render_template('replit.html',
        title="REPLIT",
        subtitle="МОНИТОРИНГ СИСТЕМЫ",
        bot_online=bot_instance is not None and bot_instance.is_ready(),
        status=replit_pinger.get_status()
    )

# API маршруты
@app.route('/api/personality/mode', methods=['POST'])
def api_set_personality_mode():
    data = request.json
    mode = data.get('mode')
    if murzya_instance and murzya_instance.set_mode(mode):
        return jsonify({'success': True, 'message': f'Режим изменен на {mode}'})
    return jsonify({'success': False, 'message': 'Ошибка'})

@app.route('/api/bot/gender', methods=['POST'])
def api_set_bot_gender():
    data = request.json
    gender = data.get('gender')
    if murzya_instance and murzya_instance.set_gender(gender):
        return jsonify({'success': True, 'message': f'Род изменен на {gender}'})
    return jsonify({'success': False, 'message': 'Ошибка'})

@app.route('/api/personality/toxicity', methods=['POST'])
def api_set_toxicity():
    data = request.json
    level = data.get('level')
    if murzya_instance and murzya_instance.set_toxicity(level):
        return jsonify({'success': True, 'message': f'Токсичность изменена на {level}'})
    return jsonify({'success': False, 'message': 'Ошибка'})

@app.route('/api/server/<guild_id>/toggle', methods=['POST'])
def api_toggle_server(guild_id):
    data = request.json
    enabled = data.get('enabled', True)
    if database_instance:
        database_instance.save_guild_settings(guild_id, enabled=enabled)
    return jsonify({'success': True, 'message': f'Сервер {"включен" if enabled else "выключен"}'})

@app.route('/api/server/<guild_id>/mode', methods=['POST'])
def api_set_server_mode(guild_id):
    data = request.json
    mode = data.get('mode')

    global config
    config['personality_mode'] = mode
    save_config(config)

    if murzya_instance:
        murzya_instance.set_mode(mode)

    return jsonify({'success': True, 'message': f'Режим изменен на {mode}'})

@app.route('/api/server/<guild_id>/gender', methods=['POST'])
def api_set_server_gender(guild_id):
    data = request.json
    gender = data.get('gender')

    global config
    config['bot_gender'] = gender
    save_config(config)

    if murzya_instance:
        murzya_instance.set_gender(gender)

    return jsonify({'success': True, 'message': f'Род изменен на {gender}'})

@app.route('/api/server/<guild_id>/toxicity', methods=['POST'])
def api_set_server_toxicity(guild_id):
    data = request.json
    level = data.get('level')

    global config
    config['toxicity_level'] = int(level)
    save_config(config)

    if murzya_instance:
        murzya_instance.set_toxicity(int(level))

    return jsonify({'success': True, 'message': f'Токсичность изменена на {level}/10'})

@app.route('/api/ai/toggle', methods=['POST'])
def api_toggle_ai():
    if config_instance:
        current = config_instance.get('ai_enabled', True)
        config_instance['ai_enabled'] = not current
        save_config(config_instance)
        if ai_client_instance:
            ai_client_instance.enabled = not current
    return jsonify({'success': True, 'message': f'ИИ {"включен" if not current else "выключен"}'})

@app.route('/api/ai/test', methods=['POST'])
def api_test_ai():
    return jsonify({
        'success': True,
        'response': 'Тестовый ответ: Чики-брики! В Зоне всё спокойно.',
        'time': 100
    })

@app.route('/health')
def health_check():
    return jsonify({'status': 'healthy', 'service': 'Мурзя'})

@app.route('/ping')
def ping_endpoint():
    return 'pong'

@app.route('/static/<path:filename>')
def serve_static(filename):
    return send_from_directory('static', filename)

def start_web_panel():
        @app.route('/api/personality/mode', methods=['POST'])
        def set_personality_mode_api():
            data = request.json
            mode = data.get('mode')
            if murzya_instance.set_mode(mode):
                return jsonify({'success': True, 'message': f'Режим {mode} активирован'})
            return jsonify({'success': False, 'message': 'Ошибка смены режима'})

        @app.route('/api/bot/gender', methods=['POST'])
        def set_bot_gender_api():
            data = request.json
            gender = data.get('gender')
            if murzya_instance.set_gender(gender):
                return jsonify({'success': True, 'message': f'Род изменен на {gender}'})
            return jsonify({'success': False, 'message': 'Ошибка смены рода'})

        @app.route('/api/personality/toxicity', methods=['POST'])
        def set_toxicity_api():
            data = request.json
            level = data.get('level')
            if murzya_instance.set_toxicity(level):
                return jsonify({'success': True, 'message': f'Уровень токсичности: {level}'})
            return jsonify({'success': False, 'message': 'Ошибка настройки'})

        @app.route('/api/visual_mode', methods=['POST'])
        def set_visual_mode_api():
            data = request.json
            mode = data.get('mode')
            if mode in ['stalker', 'hacker', 'classic', 'anomaly', 'desert']:
                config_instance['visual_mode'] = mode
                from main import save_config
                save_config(config_instance)
                return jsonify({'success': True, 'message': 'Визуальный режим изменен'})
            return jsonify({'success': False, 'message': 'Неверный режим'})

        @app.route('/api/bot/setting', methods=['POST'])
        def set_bot_setting_api():
            data = request.json
            setting = data.get('setting')
            value = data.get('value')
            
            if setting in config_instance:
                config_instance[setting] = value
                from main import save_config
                save_config(config_instance)
                
                # Update instances if needed
                if setting == 'personality_mode':
                    murzya_instance.set_mode(value)
                elif setting == 'bot_gender':
                    murzya_instance.set_gender(value)
                elif setting == 'toxicity_level':
                    murzya_instance.set_toxicity(value)
                    
                return jsonify({'success': True, 'message': 'Настройка сохранена'})
            return jsonify({'success': False, 'message': 'Настройка не найдена'})

    def run_flask():
        port = 5000
        print(f"🌐 Веб-панель: http://0.0.0.0:{port}")
        app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)

    thread = Thread(target=run_flask, daemon=True)
    thread.start()

# ========== СОЗДАНИЕ HTML ШАБЛОНОВ ==========
def create_templates():
    os.makedirs('templates', exist_ok=True)
    os.makedirs('static', exist_ok=True)

    # Base template
    base_html = '''<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{% block title %}СТАЛКЕР: МУРЗЯ{% endblock %}</title>
    <link rel="stylesheet" href="/static/style.css">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">
    <style>
        @keyframes scanline {
            0% { transform: translateY(0px); }
            100% { transform: translateY(100vh); }
        }
        @keyframes anomaly-pulse {
            0% { opacity: 0.2; transform: scale(1); }
            100% { opacity: 0.4; transform: scale(1.1); }
        }
        @keyframes status-pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.7; }
        }
    </style>
</head>
<body>
    <div class="radiation-overlay"></div>
    <div class="data-stream"></div>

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
                    <i class="fas fa-tachometer-alt"></i>
                    <span>ДАШБОРД</span>
                </a>
                <a href="/servers" class="nav-item {% if 'servers' in request.path %}active{% endif %}">
                    <i class="fas fa-satellite-dish"></i>
                    <span>СЕРВЕРЫ</span>
                </a>
                <a href="/personality" class="nav-item {% if 'personality' in request.path %}active{% endif %}">
                    <i class="fas fa-user-secret"></i>
                    <span>ЛИЧНОСТЬ</span>
                </a>
                <a href="/ai" class="nav-item {% if '/ai' in request.path %}active{% endif %}">
                    <i class="fas fa-brain"></i>
                    <span>ИИ СИСТЕМА</span>
                </a>
                <a href="/logs" class="nav-item {% if 'logs' in request.path %}active{% endif %}">
                    <i class="fas fa-scroll"></i>
                    <span>ЛОГИ</span>
                </a>
                <a href="/replit" class="nav-item {% if 'replit' in request.path %}active{% endif %}">
                    <i class="fas fa-server"></i>
                    <span>СИСТЕМА</span>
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
                    <h2>{{ title }}</h2>
                    <p class="subtitle">{{ subtitle }}</p>
                </div>
                <div class="header-actions">
                    <div class="time-display" id="currentTime">
                        <i class="fas fa-clock"></i>
                        <span id="timeText">...</span>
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
            const timeString = now.toLocaleTimeString('ru-RU');
            const dateString = now.toLocaleDateString('ru-RU');
            const timeElement = document.getElementById('timeText');
            if (timeElement) {
                timeElement.textContent = `${timeString} | ${dateString}`;
            }
        }
        setInterval(updateTime, 1000);
        updateTime();

        function showNotification(message, type = 'info') {
            const notification = document.createElement('div');
            notification.className = `notification notification-${type}`;
            notification.innerHTML = `
                <i class="fas fa-${type === 'success' ? 'check-circle' : type === 'error' ? 'exclamation-circle' : 'info-circle'}"></i>
                <span>${message}</span>
                <button onclick="this.parentElement.remove()"><i class="fas fa-times"></i></button>
            `;
            document.body.appendChild(notification);
            setTimeout(() => notification.remove(), 5000);
        }
    </script>
</body>
</html>'''

    with open('templates/base.html', 'w', encoding='utf-8') as f:
        f.write(base_html)

    # Dashboard template
    dashboard_html = '''{% extends "base.html" %}
{% block content %}
<div class="dashboard-container">
    <div class="stats-grid">
        <div class="stat-card">
            <div class="stat-icon">
                <i class="fas fa-server"></i>
            </div>
            <div class="stat-content">
                <h3>{{ stats.servers }}</h3>
                <p>СЕРВЕРОВ</p>
            </div>
        </div>

        <div class="stat-card">
            <div class="stat-icon">
                <i class="fas fa-comment-dots"></i>
            </div>
            <div class="stat-content">
                <h3>{{ stats.total_messages }}</h3>
                <p>СООБЩЕНИЙ</p>
            </div>
        </div>

        <div class="stat-card">
            <div class="stat-icon">
                <i class="fas fa-brain"></i>
            </div>
            <div class="stat-content">
                <h3 class="{% if ai_working %}success{% else %}danger{% endif %}">
                    {% if ai_working %}АКТИВНО{% else %}ОШИБКА{% endif %}
                </h3>
                <p>ИИ СИСТЕМА</p>
            </div>
        </div>

        <div class="stat-card">
            <div class="stat-icon">
                <i class="fas fa-clock"></i>
            </div>
            <div class="stat-content">
                <h3>{{ stats.uptime }}</h3>
                <p>АПТАЙМ</p>
            </div>
        </div>
    </div>

    <div class="section">
        <h3 class="section-title">
            <i class="fas fa-bolt"></i>
            БЫСТРЫЕ ДЕЙСТВИЯ
        </h3>
        <div class="actions-grid">
            <button class="action-btn" onclick="toggleAI()">
                <div class="action-icon">
                    <i class="fas fa-power-off"></i>
                </div>
                <div class="action-text">
                    <span class="action-title">{% if ai_enabled %}ВЫКЛ ИИ{% else %}ВКЛ ИИ{% endif %}</span>
                    <span class="action-desc">ПЕРЕКЛЮЧИТЬ ИИ</span>
                </div>
            </button>

            <button class="action-btn" onclick="toggleAutoComments()">
                <div class="action-icon">
                    <i class="fas fa-robot"></i>
                </div>
                <div class="action-text">
                    <span class="action-title">{% if auto_comments %}ВЫКЛ АВТООТВЕТЫ{% else %}ВКЛ АВТООТВЕТЫ{% endif %}</span>
                    <span class="action-desc">АВТООТВЕТЫ</span>
                </div>
            </button>

            <button class="action-btn btn-danger" onclick="testAI()">
                <div class="action-icon">
                    <i class="fas fa-vial"></i>
                </div>
                <div class="action-text">
                    <span class="action-title">ТЕСТ ИИ</span>
                    <span class="action-desc">ПРОВЕРКА</span>
                </div>
            </button>

            <button class="action-btn btn-warning" onclick="restartBot()">
                <div class="action-icon">
                    <i class="fas fa-redo"></i>
                </div>
                <div class="action-text">
                    <span class="action-title">ПЕРЕЗАПУСК</span>
                    <span class="action-desc">ПЕРЕЗАГРУЗИТЬ</span>
                </div>
            </button>
        </div>
    </div>

    <div class="section">
        <h3 class="section-title">
            <i class="fas fa-list"></i>
            АКТИВНЫЕ СЕРВЕРЫ
        </h3>
        <div class="table-container">
            <table class="data-table">
                <thead>
                    <tr>
                        <th width="40"></th>
                        <th>СЕРВЕР</th>
                        <th width="100">УЧАСТНИКИ</th>
                        <th width="100">СООБЩЕНИЙ</th>
                        <th width="100">СТАТУС</th>
                        <th width="100">ДЕЙСТВИЯ</th>
                    </tr>
                </thead>
                <tbody>
                    {% for server in recent_servers %}
                    <tr>
                        <td>
                            {% if server.icon %}
                            <img src="{{ server.icon }}" alt="{{ server.name }}" class="table-avatar">
                            {% else %}
                            <div class="table-avatar default">
                                <i class="fas fa-server"></i>
                            </div>
                            {% endif %}
                        </td>
                        <td>
                            <div class="server-info-compact">
                                <strong>{{ server.name|truncate(20) }}</strong>
                                <small>{{ server.owner|truncate(15) }}</small>
                            </div>
                        </td>
                        <td class="text-center">
                            <span class="count-badge">{{ server.members }}</span>
                        </td>
                        <td class="text-center">
                            <span class="count-badge">{{ server.messages }}</span>
                        </td>
                        <td class="status-cell">
                            <span class="status-badge {% if server.enabled %}enabled{% else %}disabled{% endif %}">
                                {% if server.enabled %}АКТИВЕН{% else %}ОТКЛ{% endif %}
                            </span>
                        </td>
                        <td class="actions-cell">
                            <div class="action-buttons">
                                <a href="/server/{{ server.id }}" class="action-btn-table" title="Настройки">
                                    <i class="fas fa-cog"></i>
                                </a>
                            </div>
                        </td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    </div>
</div>

<script>
function toggleAI() {
    fetch('/api/ai/toggle', { method: 'POST' }).then(() => location.reload());
}
function toggleAutoComments() {
    fetch('/api/settings/toggle_autocomments', { method: 'POST' }).then(() => location.reload());
}
function testAI() {
    fetch('/api/ai/test', { method: 'POST' })
        .then(r => r.json())
        .then(data => showNotification(data.success ? 'ИИ работает' : 'Ошибка ИИ'));
}
function restartBot() {
    if (confirm('Перезапустить бота?')) {
        fetch('/api/bot/restart', { method: 'POST' });
    }
}
</script>
{% endblock %}'''

    with open('templates/dashboard.html', 'w', encoding='utf-8') as f:
        f.write(dashboard_html)

    # Personality template
    personality_html = '''{% extends "base.html" %}
{% block content %}
<div class="settings-container">
    <div class="section">
        <h3 class="section-title">
            <i class="fas fa-user"></i>
            ТЕКУЩИЕ НАСТРОЙКИ
        </h3>
        <div class="personality-status-card">
            <div class="status-row">
                <div class="status-item">
                    <span class="status-label">РЕЖИМ:</span>
                    <span class="status-value">{{ personality_mode }}</span>
                </div>
                <div class="status-item">
                    <span class="status-label">РОД:</span>
                    <span class="status-value">{{ bot_gender_icon }} {{ bot_gender_text }}</span>
                </div>
                <div class="status-item">
                    <span class="status-label">ТОКСИЧНОСТЬ:</span>
                    <span class="status-value">{{ toxicity_level }}/10</span>
                </div>
            </div>
        </div>
    </div>

    <div class="section">
        <h3 class="section-title">
            <i class="fas fa-sliders-h"></i>
            СМЕНА РЕЖИМА
        </h3>
        <div class="modes-grid">
            {% for mode in available_modes %}
            <div class="mode-card {% if personality_mode == mode.id %}active{% endif %}">
                <div class="mode-icon">
                    {% if mode.id == 'normal' %}<i class="fas fa-user"></i>
                    {% elif mode.id == 'toxic' %}<i class="fas fa-skull"></i>
                    {% elif mode.id == 'anime' %}<i class="fas fa-heart"></i>
                    {% elif mode.id == 'peaceful' %}<i class="fas fa-dove"></i>
                    {% elif mode.id == 'baiter' %}<i class="fas fa-comment-dots"></i>{% endif %}
                </div>
                <div class="mode-content">
                    <h4>{{ mode.name }}</h4>
                    <p>{{ mode.description }}</p>
                </div>
                <button class="btn btn-sm {% if personality_mode == mode.id %}btn-primary{% else %}btn-secondary{% endif %}"
                        onclick="setPersonalityMode('{{ mode.id }}')">
                    {% if personality_mode == mode.id %}ВЫБРАНО{% else %}ВЫБРАТЬ{% endif %}
                </button>
            </div>
            {% endfor %}
        </div>
    </div>

    <div class="section">
        <h3 class="section-title">
            <i class="fas fa-venus-mars"></i>
            СМЕНА РОДА
        </h3>
        <div class="gender-selector">
            <div class="gender-option {% if bot_gender == 'female' %}active{% endif %}" onclick="setBotGender('female')">
                <div class="gender-icon">
                    <i class="fas fa-venus"></i>
                </div>
                <div class="gender-info">
                    <h4>ЖЕНСКИЙ</h4>
                    <p>👩 ДЕВУШКА-БОТ</p>
                </div>
                {% if bot_gender == 'female' %}
                <div class="selected-indicator">
                    <i class="fas fa-check"></i>
                </div>
                {% endif %}
            </div>

            <div class="gender-option {% if bot_gender == 'male' %}active{% endif %}" onclick="setBotGender('male')">
                <div class="gender-icon">
                    <i class="fas fa-mars"></i>
                </div>
                <div class="gender-info">
                    <h4>МУЖСКОЙ</h4>
                    <p>👨 ПАРЕНЬ-БОТ</p>
                </div>
                {% if bot_gender == 'male' %}
                <div class="selected-indicator">
                    <i class="fas fa-check"></i>
                </div>
                {% endif %}
            </div>
        </div>
    </div>

    <div class="section">
        <h3 class="section-title">
            <i class="fas fa-bomb"></i>
            ТОКСИЧНОСТЬ
        </h3>
        <div class="toxicity-slider">
            <div class="slider-header">
                <span>ТЕКУЩИЙ: <strong id="toxicityValue">{{ toxicity_level }}/10</strong></span>
            </div>
            <input type="range" min="1" max="10" value="{{ toxicity_level }}" 
                   class="toxicity-range" id="toxicitySlider"
                   oninput="updateToxicityValue(this.value)">
            <div class="slider-labels">
                <span>МЯГКИЙ</span>
                <span>СРЕДНИЙ</span>
                <span>МАКСИМУМ</span>
            </div>
            <button class="btn btn-primary" onclick="saveToxicityLevel()">
                <i class="fas fa-save"></i>
                СОХРАНИТЬ
            </button>
        </div>
    </div>
</div>

<script>
function setPersonalityMode(mode) {
    fetch('/api/personality/mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: mode })
    }).then(r => r.json()).then(data => {
        showNotification(data.message, data.success ? 'success' : 'error');
        if (data.success) setTimeout(() => location.reload(), 1500);
    });
}

function setBotGender(gender) {
    fetch('/api/bot/gender', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ gender: gender })
    }).then(r => r.json()).then(data => {
        showNotification(data.message, data.success ? 'success' : 'error');
        if (data.success) setTimeout(() => location.reload(), 1500);
    });
}

function updateToxicityValue(value) {
    document.getElementById('toxicityValue').textContent = value + '/10';
}

function saveToxicityLevel() {
    const level = document.getElementById('toxicitySlider').value;
    fetch('/api/personality/toxicity', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ level: parseInt(level) })
    }).then(r => r.json()).then(data => {
        showNotification(data.message, data.success ? 'success' : 'error');
        if (data.success) setTimeout(() => location.reload(), 1500);
    });
}
</script>
{% endblock %}'''

    with open('templates/personality.html', 'w', encoding='utf-8') as f:
        f.write(personality_html)

    # CSS файл
    css = '''/* ========== ХАКЕРСКИЙ СТИЛЬ S.T.A.L.K.E.R ========== */
:root {
    --zone-green: #00ff9d;
    --zone-cyan: #00ffff;
    --zone-orange: #ff9d00;
    --zone-red: #ff3d3d;
    --zone-dark: #0a0a0a;
    --zone-darker: #050505;
    --zone-gray: #1a1a1a;
    --zone-light: #33ffcc;
}

* {
    margin: 0;
    padding: 0;
    box-sizing: border-box;
}

body {
    font-family: 'Courier New', monospace;
    background-color: var(--zone-darker);
    color: var(--zone-green);
    min-height: 100vh;
    overflow-x: hidden;
    position: relative;
    background-image: 
        linear-gradient(rgba(0, 255, 157, 0.05) 1px, transparent 1px),
        linear-gradient(90deg, rgba(0, 255, 157, 0.05) 1px, transparent 1px);
    background-size: 50px 50px;
}

.radiation-overlay {
    position: fixed;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    background: repeating-radial-gradient(
        circle at 50% 50%,
        rgba(255, 61, 61, 0.05) 0px,
        rgba(255, 61, 61, 0.05) 1px,
        transparent 1px,
        transparent 2px
    );
    pointer-events: none;
    z-index: 9996;
    animation: radiation-scan 20s linear infinite;
}

.data-stream {
    position: absolute;
    top: 0;
    left: 0;
    width: 100%;
    height: 100%;
    background: linear-gradient(
        0deg,
        transparent 0%,
        rgba(0, 255, 157, 0.05) 10%,
        transparent 20%,
        transparent 80%,
        rgba(0, 255, 255, 0.05) 90%,
        transparent 100%
    );
    background-size: 100% 50px;
    animation: data-stream 2s linear infinite;
    pointer-events: none;
    z-index: 1;
}

@keyframes radiation-scan {
    0% { transform: rotate(0deg); }
    100% { transform: rotate(360deg); }
}

@keyframes data-stream {
    0% { background-position: 0 0; }
    100% { background-position: 0 50px; }
}

.app-container {
    display: grid;
    grid-template-columns: 280px 1fr;
    min-height: 100vh;
    position: relative;
}

/* САЙДБАР */
.sidebar {
    background: linear-gradient(180deg, 
        rgba(5, 5, 5, 0.98) 0%, 
        rgba(10, 10, 10, 0.95) 100%);
    border-right: 2px solid var(--zone-green);
    box-shadow: 0 0 20px rgba(0, 255, 157, 0.3);
    display: flex;
    flex-direction: column;
    position: relative;
    overflow: hidden;
    z-index: 10;
}

.sidebar-header {
    padding: 2rem 1.5rem 1.5rem;
    border-bottom: 1px solid rgba(0, 255, 157, 0.3);
}

.logo {
    display: flex;
    align-items: center;
    gap: 1rem;
}

.logo-icon {
    width: 50px;
    height: 50px;
    background: radial-gradient(circle, 
        rgba(0, 255, 157, 1) 0%, 
        rgba(0, 255, 255, 0.8) 50%, 
        transparent 100%);
    border: 2px solid var(--zone-cyan);
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.5rem;
    color: white;
    box-shadow: 0 0 20px rgba(0, 255, 157, 0.6);
    animation: pulse 2s infinite;
}

@keyframes pulse {
    0%, 100% { box-shadow: 0 0 20px rgba(0, 255, 157, 0.4); }
    50% { box-shadow: 0 0 30px rgba(0, 255, 157, 0.8); }
}

.logo-text h1 {
    font-size: 1.5rem;
    font-weight: 700;
    color: var(--zone-cyan);
    margin-bottom: 0.25rem;
    text-shadow: 0 0 10px rgba(0, 255, 255, 0.5);
}

.logo-text p {
    font-size: 0.75rem;
    color: var(--zone-green);
    letter-spacing: 2px;
}

.sidebar-nav {
    padding: 1.5rem;
    flex: 1;
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
}

.nav-item {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 1rem 1.25rem;
    color: var(--zone-light);
    text-decoration: none;
    background: rgba(10, 10, 10, 0.9);
    border: 1px solid rgba(0, 255, 157, 0.2);
    border-radius: 0;
    transition: all 0.3s ease;
    font-weight: 500;
}

.nav-item:hover {
    background: rgba(0, 255, 157, 0.1);
    border-color: var(--zone-green);
    color: white;
    transform: translateX(5px);
}

.nav-item.active {
    background: rgba(0, 255, 157, 0.15);
    border-color: var(--zone-cyan);
    color: var(--zone-cyan);
    box-shadow: 0 0 15px rgba(0, 255, 157, 0.3);
}

.nav-item i {
    font-size: 1.1rem;
    width: 20px;
    color: var(--zone-green);
}

.sidebar-footer {
    padding: 1.5rem;
    border-top: 1px solid rgba(0, 255, 157, 0.3);
}

.bot-status {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 1rem;
    background: rgba(0, 0, 0, 0.8);
    border: 1px solid rgba(0, 255, 157, 0.3);
}

.status-dot {
    width: 12px;
    height: 12px;
    border-radius: 50%;
}

.status-dot.online {
    background: var(--zone-green);
    box-shadow: 0 0 15px rgba(0, 255, 157, 0.8);
    animation: status-pulse 2s infinite;
}

.status-dot.offline {
    background: var(--zone-red);
    box-shadow: 0 0 15px rgba(255, 61, 61, 0.8);
}

.status-text {
    font-size: 0.875rem;
    font-weight: 700;
    color: var(--zone-light);
}

/* ОСНОВНОЙ КОНТЕНТ */
.main-content {
    background: rgba(5, 5, 5, 0.7);
    overflow-y: auto;
}

.content-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 1.5rem 2rem;
    border-bottom: 2px solid var(--zone-green);
    background: linear-gradient(180deg, 
        rgba(10, 10, 10, 0.95) 0%, 
        rgba(5, 5, 5, 0.9) 100%);
    position: sticky;
    top: 0;
    z-index: 5;
}

.header-left h2 {
    font-size: 1.8rem;
    font-weight: 700;
    color: var(--zone-cyan);
    margin-bottom: 0.5rem;
    text-shadow: 0 0 10px rgba(0, 255, 255, 0.5);
}

.subtitle {
    color: var(--zone-green);
    font-size: 0.875rem;
}

.time-display {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.75rem 1.25rem;
    background: rgba(0, 0, 0, 0.8);
    border: 1px solid var(--zone-green);
    font-size: 0.875rem;
    color: var(--zone-light);
}

.content-wrapper {
    padding: 2rem;
}

/* СТАТИСТИКА */
.dashboard-container {
    display: flex;
    flex-direction: column;
    gap: 2.5rem;
}

.stats-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
    gap: 1.5rem;
}

.stat-card {
    background: linear-gradient(135deg, 
        rgba(10, 10, 10, 0.95) 0%, 
        rgba(5, 5, 5, 0.9) 100%);
    border: 2px solid var(--zone-green);
    border-image: linear-gradient(45deg, var(--zone-green), var(--zone-cyan)) 1;
    border-radius: 0;
    padding: 1.75rem;
    display: flex;
    align-items: center;
    gap: 1.5rem;
    transition: all 0.4s ease;
}

.stat-card:hover {
    border-color: var(--zone-cyan);
    box-shadow: 0 0 30px rgba(0, 255, 157, 0.4);
    transform: translateY(-5px);
}

.stat-icon {
    width: 60px;
    height: 60px;
    background: linear-gradient(135deg, 
        rgba(0, 255, 157, 0.2) 0%, 
        rgba(0, 255, 255, 0.1) 100%);
    border: 2px solid var(--zone-green);
    border-radius: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.5rem;
    color: var(--zone-cyan);
}

.stat-content h3 {
    font-size: 2.2rem;
    font-weight: 900;
    color: var(--zone-cyan);
    margin-bottom: 0.5rem;
    text-shadow: 0 0 10px rgba(0, 255, 255, 0.5);
}

.stat-content p {
    font-size: 0.875rem;
    color: var(--zone-green);
    text-transform: uppercase;
}

/* СЕКЦИИ */
.section {
    background: linear-gradient(135deg, 
        rgba(10, 10, 10, 0.95) 0%, 
        rgba(5, 5, 5, 0.9) 100%);
    border: 2px solid var(--zone-green);
    border-image: linear-gradient(45deg, var(--zone-green), transparent) 1;
    border-radius: 0;
    padding: 2rem;
    position: relative;
}

.section-title {
    display: flex;
    align-items: center;
    gap: 1rem;
    font-size: 1.5rem;
    font-weight: 700;
    color: var(--zone-cyan);
    text-shadow: 0 0 10px rgba(0, 255, 255, 0.3);
    margin-bottom: 1.5rem;
}

/* КНОПКИ */
.btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 0.75rem;
    padding: 1rem 1.75rem;
    border: 2px solid;
    border-radius: 0;
    font-size: 0.875rem;
    font-weight: 700;
    cursor: pointer;
    transition: all 0.3s ease;
    text-transform: uppercase;
    font-family: 'Courier New', monospace;
}

.btn-primary {
    background: linear-gradient(135deg, 
        rgba(0, 255, 157, 0.1) 0%, 
        rgba(0, 255, 255, 0.05) 100%);
    border-color: var(--zone-green);
    color: var(--zone-light);
}

.btn-primary:hover {
    background: linear-gradient(135deg, 
        rgba(0, 255, 157, 0.2) 0%, 
        rgba(0, 255, 255, 0.1) 100%);
    border-color: var(--zone-cyan);
    color: var(--zone-cyan);
    box-shadow: 0 0 25px rgba(0, 255, 157, 0.5);
}

.btn-danger {
    background: linear-gradient(135deg, 
        rgba(255, 61, 61, 0.1) 0%, 
        rgba(255, 0, 0, 0.05) 100%);
    border-color: var(--zone-red);
    color: var(--zone-light);
}

.btn-danger:hover {
    border-color: #ff6666;
    box-shadow: 0 0 25px rgba(255, 61, 61, 0.5);
}

/* ТАБЛИЦЫ */
.table-container {
    overflow-x: auto;
    border: 2px solid var(--zone-green);
    background: rgba(5, 5, 5, 0.9);
}

.data-table {
    width: 100%;
    border-collapse: collapse;
    font-family: 'Courier New', monospace;
}

.data-table th {
    padding: 1.25rem 1rem;
    text-align: left;
    font-weight: 700;
    color: var(--zone-cyan);
    font-size: 0.875rem;
    border-bottom: 2px solid var(--zone-green);
    background: linear-gradient(180deg, 
        rgba(0, 255, 157, 0.1) 0%, 
        rgba(0, 255, 255, 0.05) 100%);
    text-transform: uppercase;
}

.data-table td {
    padding: 1.25rem 1rem;
    border-bottom: 1px solid rgba(0, 255, 157, 0.1);
    color: var(--zone-light);
    background: rgba(10, 10, 10, 0.7);
}

.data-table tr:hover {
    background: rgba(0, 255, 157, 0.05);
}

/* УВЕДОМЛЕНИЯ */
.notification {
    position: fixed;
    top: 20px;
    right: 20px;
    padding: 1.5rem 2rem;
    background: linear-gradient(135deg, 
        rgba(10, 10, 10, 0.95) 0%, 
        rgba(5, 5, 5, 0.9) 100%);
    border: 2px solid;
    border-image: linear-gradient(45deg, var(--zone-green), var(--zone-cyan)) 1;
    color: var(--zone-light);
    z-index: 10000;
    display: flex;
    align-items: center;
    gap: 1rem;
    font-family: 'Courier New', monospace;
    animation: slide-in 0.3s ease;
    box-shadow: 0 0 30px rgba(0, 255, 157, 0.3);
    max-width: 400px;
}

.notification-success {
    border-color: var(--zone-green);
    color: var(--zone-green);
}

.notification-error {
    border-color: var(--zone-red);
    color: var(--zone-red);
}

@keyframes slide-in {
    from { transform: translateX(100%); opacity: 0; }
    to { transform: translateX(0); opacity: 1; }
}

/* АДАПТИВНОСТЬ */
@media (max-width: 1024px) {
    .app-container {
        grid-template-columns: 1fr;
    }
    .sidebar {
        display: none;
    }
    .stats-grid {
        grid-template-columns: repeat(2, 1fr);
    }
}

@media (max-width: 768px) {
    .stats-grid {
        grid-template-columns: 1fr;
    }
    .content-header {
        flex-direction: column;
        gap: 1.5rem;
    }
}'''

    with open('static/style.css', 'w', encoding='utf-8') as f:
        f.write(css)

# ========== СОБЫТИЯ DISCORD ==========
@bot.event
async def on_ready():
    print(f'✅ МУРЗЯ ОНЛАЙН!')
    print(f'👑 Бот: {bot.user.name}')
    print(f'🌐 Серверов: {len(bot.guilds)}')

    # Создаем настройки для всех серверов
    for guild in bot.guilds:
        settings = Database.get_guild_settings(str(guild.id))
        if not settings:
            Database.save_guild_settings(str(guild.id))

    activity = discord.Activity(
        type=discord.ActivityType.watching,
        name="за сталкерами | !панель"
    )
    await bot.change_presence(activity=activity)

    # Тестируем AI
    if ai_client.enabled:
        success = await ai_client.test_connection()
        if success:
            print(f"✅ AI система подключена!")
        else:
            print(f"⚠️ AI система недоступна: {ai_client.last_error}")

    # Запускаем веб-панель
    global bot_instance, config_instance, ai_client_instance, murzya_instance, database_instance
    bot_instance = bot
    config_instance = config
    ai_client_instance = ai_client
    murzya_instance = murzya
    database_instance = Database

    # Создаем шаблоны если их нет
    if not os.path.exists('templates/base.html'):
        create_templates()

    start_web_panel()
    replit_pinger.start_auto_ping(interval_minutes=4)

    print("\n" + "="*50)
    print("🟢 Бот готов! Используйте !панель для управления")
    print("="*50)

@bot.event
async def on_message(message):
    if message.author.bot:
        return

    Database.update_stats(str(message.guild.id) if message.guild else "0", str(message.author.id))

    if message.guild:
        settings = Database.get_guild_settings(str(message.guild.id))
        if not settings or not settings['enabled']:
            return

    # Авто-комментарии
    if message.guild:
        settings = Database.get_guild_settings(str(message.guild.id))
        if settings and settings.get('auto_comments', True):
            if random.random() < 0.02:
                response = await murzya.get_response("auto", "")
                await message.channel.send(response)

    # Реакция на упоминания
    if bot.user.mentioned_in(message) or 'мурзя' in message.content.lower():
        if 'привет' in message.content.lower():
            response = await murzya.get_response("greeting", message.content)
        elif '?' in message.content:
            response = await murzya.get_response("question", message.content)
        else:
            response = await murzya.get_response("question", message.content)

        await message.reply(response)
        Database.log_message(
            str(message.guild.id) if message.guild else "0",
            str(message.author.id),
            message.content[:50],
            response[:100]
        )

    await bot.process_commands(message)

# ========== КОМАНДЫ ==========
@bot.command(name='панель')
async def panel_command(ctx):
    embed = discord.Embed(
        title="🌐 Панель управления Мурзей",
        description=f"Управляйте ботом через веб-интерфейс",
        color=0x00ff9d
    )
    embed.add_field(name="Локальный адрес", value=f"http://localhost:{config.get('web_port', 5000)}", inline=False)

    repl_slug = os.environ.get('REPL_SLUG')
    if repl_slug:
        embed.add_field(name="Онлайн адрес", value=f"https://{repl_slug}.repl.co", inline=False)

    await ctx.send(embed=embed)

@bot.command(name='режим')
async def mode_command(ctx, mode=None):
    available_modes = ['normal', 'toxic', 'anime', 'peaceful', 'baiter']

    if not mode:
        embed = discord.Embed(title="🎭 Доступные режимы", color=0x00ff9d)
        for m in available_modes:
            status = "✅" if personality.current_mode == m else "➖"
            embed.add_field(name=f"{status} {m}", value="", inline=False)
        await ctx.send(embed=embed)
        return

    mode = mode.lower()
    if mode in available_modes:
        if murzya.set_mode(mode):
            embed = discord.Embed(
                title="✅ Режим изменен",
                description=f"Теперь я в режиме **{mode}**!",
                color=0x00ff9d
            )
            test_response = await murzya.get_response("greeting", "")
            embed.add_field(name="Пример:", value=test_response, inline=False)
            await ctx.send(embed=embed)
        else:
            await ctx.send("❌ Ошибка изменения режима")
    else:
        await ctx.send(f"❌ Неизвестный режим. Доступно: {', '.join(available_modes)}")

@bot.command(name='род')
async def gender_command(ctx, gender=None):
    if not gender:
        current_gender = personality.gender
        gender_text = "👩 Женский" if current_gender == 'female' else "👨 Мужской"
        embed = discord.Embed(
            title="⚧ Текущий род бота",
            description=f"**{gender_text}**",
            color=0xff69b4 if current_gender == 'female' else 0x1e90ff
        )
        await ctx.send(embed=embed)
        return

    gender = gender.lower()
    if gender in ['женский', 'female', 'девушка']:
        if murzya.set_gender('female'):
            embed = discord.Embed(
                title="✅ Род изменен",
                description="Теперь я **девушка-бот**! 👩",
                color=0xff69b4
            )
            await ctx.send(embed=embed)
    elif gender in ['мужской', 'male', 'парень']:
        if murzya.set_gender('male'):
            embed = discord.Embed(
                title="✅ Род изменен",
                description="Теперь я **парень-бот**! 👨",
                color=0x1e90ff
            )
            await ctx.send(embed=embed)
    else:
        await ctx.send("❌ Неизвестный род. Используйте: `женский` или `мужской`")

@bot.command(name='токсичность')
async def toxicity_command(ctx, level: int = None):
    if level is None:
        await ctx.send(f"📊 Текущий уровень токсичности: **{personality.toxicity_level}/10**")
        return

    if 1 <= level <= 10:
        if murzya.set_toxicity(level):
            await ctx.send(f"✅ Уровень токсичности установлен на **{level}/10**")
        else:
            await ctx.send("❌ Ошибка установки уровня")
    else:
        await ctx.send("❌ Уровень должен быть от 1 до 10")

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
    else:
        print("❌ DISCORD ТОКЕН НЕ НАЙДЕН!")
        print("🌐 Работаю только в режиме веб-панели...")

        # Инициализируем для веб-панели
        bot_instance = None
        config_instance = config
        ai_client_instance = ai_client
        murzya_instance = murzya
        database_instance = Database

        if not os.path.exists('templates/base.html'):
            create_templates()

        start_web_panel()
        replit_pinger.start_auto_ping(interval_minutes=4)

        # Бесконечный цикл
        while True:
            time.sleep(60)