# audio_utils.py
import io
import wave
import numpy as np
from gtts import gTTS
from pydub import AudioSegment
import asyncio

class AudioProcessor:
    @staticmethod
    async def text_to_audio_bytes(text: str) -> bytes:
        """Конвертируем текст в сырые аудио байты"""
        try:
            # Создаем MP3 через gTTS
            tts = gTTS(text=text, lang='ru', slow=False)

            # Сохраняем в байтовый поток
            mp3_io = io.BytesIO()
            tts.write_to_fp(mp3_io)
            mp3_io.seek(0)

            # Конвертируем MP3 в PCM сырые данные
            audio = AudioSegment.from_file(mp3_io, format="mp3")

            # Экспортируем как сырые PCM данные
            pcm_data = audio.raw_data

            # Создаем WAV заголовок
            output = io.BytesIO()

            with wave.open(output, 'wb') as wav_file:
                wav_file.setnchannels(audio.channels)
                wav_file.setsampwidth(audio.sample_width)
                wav_file.setframerate(audio.frame_rate)
                wav_file.writeframes(pcm_data)

            output.seek(0)
            return output.read()

        except Exception as e:
            print(f"AudioProcessor error: {e}")
            return None