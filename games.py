import discord
from discord.ext import commands
import random
import asyncio
from typing import Optional, List, Dict
import time

class Games(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.active_games = {}
        self.user_stats = {}

    # ========== КРЕСТИКИ-НОЛИКИ ==========

    class TicTacToeGame:
        def __init__(self, player1: discord.Member, player2: discord.Member):
            self.player1 = player1  # X
            self.player2 = player2  # O
            self.board = [' ' for _ in range(9)]
            self.current_player = player1
            self.winner = None
            self.game_over = False
            self.start_time = time.time()
            self.moves = 0

        def make_move(self, position: int) -> bool:
            """Сделать ход"""
            if position < 0 or position > 8 or self.board[position] != ' ':
                return False

            symbol = '❌' if self.current_player == self.player1 else '⭕'
            self.board[position] = symbol
            self.moves += 1

            if self.check_win():
                self.winner = self.current_player
                self.game_over = True
            elif self.moves == 9:
                self.game_over = True  # Ничья
            else:
                self.switch_player()

            return True

        def switch_player(self):
            """Переключить игрока"""
            self.current_player = self.player2 if self.current_player == self.player1 else self.player1

        def check_win(self) -> bool:
            """Проверить победу"""
            win_combinations = [
                [0, 1, 2], [3, 4, 5], [6, 7, 8],  # Горизонтали
                [0, 3, 6], [1, 4, 7], [2, 5, 8],  # Вертикали
                [0, 4, 8], [2, 4, 6]              # Диагонали
            ]

            for combo in win_combinations:
                a, b, c = combo
                if self.board[a] != ' ' and self.board[a] == self.board[b] == self.board[c]:
                    return True
            return False

        def get_board_display(self) -> str:
            """Получить доску для отображения"""
            board_str = ""
            for i in range(9):
                if self.board[i] == ' ':
                    board_str += f"`{i+1}`"
                else:
                    board_str += self.board[i]

                if i % 3 == 2:
                    board_str += "\n"
                else:
                    board_str += " │ "
            return board_str

    @commands.command(name='крестики', aliases=['ttt', 'xo'])
    async def tic_tac_toe(self, ctx, opponent: Optional[discord.Member] = None):
        """Начать игру в крестики-нолики"""

        if opponent is None:
            embed = discord.Embed(
                title="🎮 КРЕСТИКИ-НОЛИКИ",
                description="Вызовите друга: `!крестики @пользователь`",
                color=0x00ff9d
            )
            embed.add_field(
                name="Правила",
                value="Игроки по очереди ставят ❌ и ⭕ на поле 3x3\n"
                      "Первый, собравший линию из 3 символов, побеждает!",
                inline=False
            )
            await ctx.send(embed=embed)
            return

        if opponent == ctx.author:
            await ctx.send("❌ Нельзя играть с самим собой!")
            return

        if opponent.bot:
            await ctx.send("❌ Нельзя играть с ботами!")
            return

        # Создаем игру
        game_id = f"{ctx.author.id}-{opponent.id}"
        if game_id in self.active_games:
            await ctx.send("❌ У вас уже есть активная игра!")
            return

        game = self.TicTacToeGame(ctx.author, opponent)
        self.active_games[game_id] = game

        # Отправляем начальное поле
        embed = discord.Embed(
            title=f"🎮 КРЕСТИКИ-НОЛИКИ: {ctx.author.name} vs {opponent.name}",
            color=0x00ff9d
        )
        embed.add_field(
            name="Поле",
            value=game.get_board_display(),
            inline=False
        )
        embed.add_field(
            name="Ход",
            value=f"Сейчас ходит: {ctx.author.mention} (❌)",
            inline=False
        )
        embed.add_field(
            name="Как ходить",
            value="Напишите цифру от 1 до 9, куда поставить символ",
            inline=False
        )
        embed.set_footer(text="Используйте !стопигру чтобы сдаться")

        await ctx.send(embed=embed)

    @commands.command(name='ход', aliases=['move'])
    async def make_move(self, ctx, position: int):
        """Сделать ход (1-9)"""
        # Найти игру пользователя
        game = None
        game_id = None

        for gid, g in self.active_games.items():
            if ctx.author in [g.player1, g.player2]:
                game = g
                game_id = gid
                break

        if not game:
            await ctx.send("❌ У вас нет активной игры!")
            return

        if game.current_player != ctx.author:
            await ctx.send("❌ Сейчас не ваш ход!")
            return

        if position < 1 or position > 9:
            await ctx.send("❌ Введите число от 1 до 9!")
            return

        # Делаем ход
        if game.make_move(position - 1):
            embed = discord.Embed(
                title=f"🎮 КРЕСТИКИ-НОЛИКИ: {game.player1.name} vs {game.player2.name}",
                color=0x00ff9d if not game.game_over else (0x00ff00 if game.winner else 0xff9900)
            )
            embed.add_field(
                name="Поле",
                value=game.get_board_display(),
                inline=False
            )

            if game.game_over:
                if game.winner:
                    embed.add_field(
                        name="🏆 ПОБЕДА!",
                        value=f"Победил: {game.winner.mention}!",
                        inline=False
                    )
                    # Обновляем статистику
                    self.update_stats(game.winner.id, 'tic_tac_toe_wins')
                else:
                    embed.add_field(
                        name="🤝 НИЧЬЯ!",
                        value="Поле заполнено!",
                        inline=False
                    )

                # Удаляем игру
                del self.active_games[game_id]
            else:
                embed.add_field(
                    name="Ход",
                    value=f"Сейчас ходит: {game.current_player.mention} "
                          f"({'❌' if game.current_player == game.player1 else '⭕'})",
                    inline=False
                )

            await ctx.send(embed=embed)
        else:
            await ctx.send("❌ Эта клетка уже занята или неверная!")

    @commands.command(name='стопигру', aliases=['сдаться', 'surrender'])
    async def stop_game(self, ctx):
        """Сдаться в текущей игре"""
        game_id = None
        opponent = None

        for gid, game in self.active_games.items():
            if ctx.author in [game.player1, game.player2]:
                opponent = game.player2 if ctx.author == game.player1 else game.player1
                game_id = gid
                break

        if game_id:
            del self.active_games[game_id]
            embed = discord.Embed(
                title="🏳️ ИГРА ОКОНЧЕНА",
                description=f"{ctx.author.mention} сдался!",
                color=0xff5555
            )
            if opponent:
                embed.add_field(name="Победитель", value=opponent.mention)
                self.update_stats(opponent.id, 'tic_tac_toe_wins')
            await ctx.send(embed=embed)
        else:
            await ctx.send("❌ У вас нет активной игры!")

    # ========== УГАДАЙ ЧИСЛО ==========

    @commands.command(name='угадай', aliases=['guess'])
    async def guess_number(self, ctx, max_number: int = 100):
        """Угадай число от 1 до N (по умолчанию 100)"""
        if max_number < 10 or max_number > 1000:
            await ctx.send("❌ Число должно быть от 10 до 1000!")
            return

        number = random.randint(1, max_number)
        attempts = 0
        max_attempts = 10

        embed = discord.Embed(
            title="🎯 УГАДАЙ ЧИСЛО",
            description=f"Я загадал число от 1 до {max_number}!\n"
                       f"У тебя {max_attempts} попыток.",
            color=0xff9900
        )
        embed.set_footer(text="Напишите число в чат")
        await ctx.send(embed=embed)

        def check(m):
            return m.author == ctx.author and m.channel == ctx.channel and m.content.isdigit()

        while attempts < max_attempts:
            try:
                msg = await self.bot.wait_for('message', timeout=30.0, check=check)
                guess = int(msg.content)
                attempts += 1

                if guess == number:
                    # Победа!
                    self.update_stats(ctx.author.id, 'guess_wins')
                    embed = discord.Embed(
                        title="🎉 ПОБЕДА!",
                        description=f"Ты угадал число {number} за {attempts} попыток!",
                        color=0x00ff00
                    )
                    await ctx.send(embed=embed)
                    return
                elif guess < number:
                    await ctx.send(f"📈 Больше! (Попытка {attempts}/{max_attempts})")
                else:
                    await ctx.send(f"📉 Меньше! (Попытка {attempts}/{max_attempts})")

            except asyncio.TimeoutError:
                await ctx.send("⏰ Время вышло!")
                return

        # Проигрыш
        embed = discord.Embed(
            title="😢 ПРОИГРЫШ",
            description=f"Ты не угадал число {number} за {max_attempts} попыток!",
            color=0xff0000
        )
        await ctx.send(embed=embed)

    # ========== КОСТИ (DICE) ==========

    @commands.command(name='кости', aliases=['dice', 'roll'])
    async def dice_roll(self, ctx, dice: str = "1d6"):
        """Бросить кости. Формат: 2d6 (2 кубика по 6 граней)"""
        try:
            if 'd' not in dice:
                await ctx.send("❌ Формат: `!кости 2d6`")
                return

            count, sides = map(int, dice.split('d'))

            if count < 1 or count > 10:
                await ctx.send("❌ Количество кубиков: 1-10")
                return

            if sides < 2 or sides > 100:
                await ctx.send("❌ Грани кубика: 2-100")
                return

            # Бросаем кости
            rolls = [random.randint(1, sides) for _ in range(count)]
            total = sum(rolls)

            # Эмодзи для кубиков
            dice_emojis = {
                1: "⚀", 2: "⚁", 3: "⚂", 
                4: "⚃", 5: "⚄", 6: "⚅"
            }

            rolls_display = []
            for roll in rolls:
                if roll <= 6:
                    rolls_display.append(f"{dice_emojis[roll]} ({roll})")
                else:
                    rolls_display.append(str(roll))

            embed = discord.Embed(
                title="🎲 БРОСОК КОСТЕЙ",
                color=0x9b59b6
            )
            embed.add_field(name="Запрос", value=dice, inline=True)
            embed.add_field(name="Результаты", value=" + ".join(rolls_display), inline=True)
            embed.add_field(name="Сумма", value=str(total), inline=True)

            # Специальные случаи
            if count == 2 and sides == 6 and rolls == [6, 6]:
                embed.set_footer(text="🎯 ДВОЙНАЯ ШЕСТЕРКА! УДАЧА!")
            elif total == count * sides:
                embed.set_footer(text="🔥 МАКСИМАЛЬНЫЙ БРОСОК!")

            await ctx.send(embed=embed)

        except ValueError:
            await ctx.send("❌ Неверный формат! Используйте: `!кости 2d6`")

    # ========== РУЛЕТКА ==========

    @commands.command(name='рулетка', aliases=['roulette'])
    async def roulette(self, ctx, ставка: int = 100):
        """Сыграть в рулетку (виртуальные деньги)"""
        if ставка <= 0:
            await ctx.send("❌ Ставка должна быть больше 0!")
            return

        # В реальном боте здесь проверка баланса
        embed = discord.Embed(
            title="🎰 РУЛЕТКА",
            description=f"Ставка: **{ставка}** монет\n"
                       f"Крутим барабан...",
            color=0xe74c3c
        )
        msg = await ctx.send(embed=embed)

        await asyncio.sleep(2)

        # Результат
        results = [
            ("🔴 КРАСНОЕ", ставка * 2, 0.49),
            ("⚫ ЧЕРНОЕ", ставка * 2, 0.49),
            ("🟢 ЗЕЛЕНОЕ", ставка * 14, 0.02)
        ]

        # Выбираем результат
        result = random.choices(
            [r[0] for r in results],
            weights=[r[2] for r in results]
        )[0]

        # Находим выигрыш
        win_multiplier = next(r[1] for r in results if r[0] == result)
        win_amount = int(ставка * (win_multiplier / ставка))

        embed = discord.Embed(
            title="🎰 РЕЗУЛЬТАТ РУЛЕТКИ",
            color=0x00ff00 if win_amount > ставка else 0xff0000
        )
        embed.add_field(name="Выпало", value=result, inline=True)
        embed.add_field(name="Ставка", value=f"{ставка} монет", inline=True)
        embed.add_field(name="Выигрыш", value=f"{win_amount} монет", inline=True)

        if win_amount > ставка:
            embed.description = f"🎉 ВЫ ВЫИГРАЛИ {win_amount - ставка} монет!"
            self.update_stats(ctx.author.id, 'roulette_wins')
        elif win_amount == ставка:
            embed.description = "🤝 ВОЗВРАТ СТАВКИ"
        else:
            embed.description = f"😢 ВЫ ПРОИГРАЛИ {ставка} монет"

        await msg.edit(embed=embed)

    # ========== ВИКТОРИНА ==========

    @commands.command(name='викторина', aliases=['quiz'])
    async def quiz(self, ctx):
        """Сыграть в викторину"""
        questions = [
            {
                "question": "Столица России?",
                "answers": ["Москва"],
                "options": ["Москва", "Санкт-Петербург", "Казань", "Новосибирск"]
            },
            {
                "question": "Сколько планет в Солнечной системе?",
                "answers": ["8", "восемь"],
                "options": ["7", "8", "9", "10"]
            },
            {
                "question": "Кто написал 'Войну и мир'?",
                "answers": ["Толстой", "Лев Толстой"],
                "options": ["Достоевский", "Толстой", "Пушкин", "Гоголь"]
            },
            {
                "question": "Какая валюта в Японии?",
                "answers": ["Иена", "йена"],
                "options": ["Доллар", "Евро", "Иена", "Юань"]
            }
        ]

        question = random.choice(questions)
        correct_answer = question["answers"][0]

        # Перемешиваем варианты
        options = question["options"].copy()
        random.shuffle(options)

        embed = discord.Embed(
            title="📚 ВИКТОРИНА",
            description=question["question"],
            color=0x3498db
        )

        # Добавляем варианты
        options_text = ""
        for i, option in enumerate(options, 1):
            options_text += f"{i}. {option}\n"

        embed.add_field(name="Варианты:", value=options_text, inline=False)
        embed.set_footer(text="У вас 20 секунд на ответ")

        await ctx.send(embed=embed)

        def check(m):
            if m.author != ctx.author or m.channel != ctx.channel:
                return False
            # Проверяем номер варианта или текст
            if m.content.isdigit():
                num = int(m.content)
                return 1 <= num <= len(options)
            return m.content.lower() in [a.lower() for a in question["answers"]]

        try:
            msg = await self.bot.wait_for('message', timeout=20.0, check=check)

            # Проверяем ответ
            user_answer = msg.content
            is_correct = False

            if user_answer.isdigit():
                selected_option = options[int(user_answer) - 1]
                is_correct = selected_option == correct_answer
            else:
                is_correct = user_answer.lower() in [a.lower() for a in question["answers"]]

            if is_correct:
                self.update_stats(ctx.author.id, 'quiz_wins')
                embed = discord.Embed(
                    title="✅ ПРАВИЛЬНО!",
                    description=f"Ответ: {correct_answer}",
                    color=0x00ff00
                )
            else:
                embed = discord.Embed(
                    title="❌ НЕПРАВИЛЬНО!",
                    description=f"Правильный ответ: {correct_answer}",
                    color=0xff0000
                )

            await ctx.send(embed=embed)

        except asyncio.TimeoutError:
            await ctx.send(f"⏰ Время вышло! Правильный ответ: {correct_answer}")

    # ========== СТАТИСТИКА ==========

    def update_stats(self, user_id: int, stat_type: str):
        """Обновить статистику игрока"""
        if user_id not in self.user_stats:
            self.user_stats[user_id] = {
                'tic_tac_toe_wins': 0,
                'guess_wins': 0,
                'roulette_wins': 0,
                'quiz_wins': 0,
                'total_games': 0
            }

        if stat_type in self.user_stats[user_id]:
            self.user_stats[user_id][stat_type] += 1
            self.user_stats[user_id]['total_games'] += 1

    @commands.command(name='игроваястата', aliases=['gamestats', 'стата'])
    async def game_stats(self, ctx, пользователь: Optional[discord.Member] = None):
        """Показать игровую статистику"""
        target = пользователь or ctx.author

        if target.id not in self.user_stats:
            embed = discord.Embed(
                title=f"📊 СТАТИСТИКА {target.name}",
                description="Еще нет игровой статистики!",
                color=0x95a5a6
            )
        else:
            stats = self.user_stats[target.id]
            embed = discord.Embed(
                title=f"📊 СТАТИСТИКА {target.name}",
                color=0x00ff9d
            )
            embed.add_field(name="🎮 Всего игр", value=stats['total_games'], inline=True)
            embed.add_field(name="❌⭕ Побед", value=stats['tic_tac_toe_wins'], inline=True)
            embed.add_field(name="🎯 Угадано чисел", value=stats['guess_wins'], inline=True)
            embed.add_field(name="🎰 Побед в рулетке", value=stats['roulette_wins'], inline=True)
            embed.add_field(name="📚 Викторин", value=stats['quiz_wins'], inline=True)

        await ctx.send(embed=embed)

    @commands.command(name='игры', aliases=['games'])
    async def games_list(self, ctx):
        """Показать все доступные игры"""
        embed = discord.Embed(
            title="🎮 ИГРОВОЙ МЕНЕДЖЕР МУРЗИ",
            description="Доступные игры:",
            color=0x00ff9d
        )

        games_info = [
            ("❌⭕ Крестики-нолики", "`!крестики @игрок`", "Сыграйте с другом"),
            ("🎯 Угадай число", "`!угадай [макс=100]`", "От 1 до N за 10 попыток"),
            ("🎲 Кости", "`!кости 2d6`", "Бросьте кубики"),
            ("🎰 Рулетка", "`!рулетка [ставка]`", "Красное/черное/зеленое"),
            ("📚 Викторина", "`!викторина`", "Ответьте на вопрос"),
            ("📊 Статистика", "`!стата [игрок]`", "Ваша игровая статистика"),
            ("♟️ Сделать ход", "`!ход 1-9`", "В крестиках-ноликах"),
            ("🏳️ Сдаться", "`!стопигру`", "Завершить текущую игру")
        ]

        for name, command, desc in games_info:
            embed.add_field(name=f"{name} - {command}", value=desc, inline=False)

        embed.set_footer(text="Используйте !правила [игра] для подробностей")
        await ctx.send(embed=embed)

    @commands.command(name='правила', aliases=['rules'])
    async def game_rules(self, ctx, игра: str = None):
        """Правила конкретной игры"""
        games_rules = {
            'крестики': {
                "title": "❌⭕ ПРАВИЛА КРЕСТИКОВ-НОЛИКОВ",
                "rules": [
                    "1. Используйте `!крестики @игрок` чтобы начать",
                    "2. Игроки ходят по очереди: ❌ начинает",
                    "3. Для хода используйте `!ход 1-9` (номера клеток)",
                    "4. Побеждает тот, кто соберет линию из 3 символов",
                    "5. Используйте `!стопигру` для сдачи"
                ]
            },
            'угадай': {
                "title": "🎯 ПРАВИЛА 'УГАДАЙ ЧИСЛО'",
                "rules": [
                    "1. Используйте `!угадай [макс]` (по умолчанию 100)",
                    "2. Я загадываю число от 1 до N",
                    "3. У вас есть 10 попыток",
                    "4. Я подсказываю 'больше' или 'меньше'",
                    "5. Угадайте число чтобы победить!"
                ]
            }
        }

        if игра and игра.lower() in games_rules:
            rules = games_rules[игра.lower()]
            embed = discord.Embed(
                title=rules["title"],
                description="\n".join(rules["rules"]),
                color=0xff9900
            )
        else:
            embed = discord.Embed(
                title="📖 ПРАВИЛА ИГР",
                description="Доступные игры: `крестики`, `угадай`\n"
                          "Используйте: `!правила [название]`",
                color=0xff9900
            )

        await ctx.send(embed=embed)

def setup(bot):
    bot.add_cog(Games(bot))