import sounddevice as sd
import numpy as np
import collections
import threading
import winsound
import asyncio
import edge_tts
import pygame
import subprocess
import config
from faster_whisper import WhisperModel

class VoiceEngine:
    def __init__(self, command_queue):
        self.command_queue = command_queue
        # VRAM Budget Rule: Strictly CPU, int8
        self.model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")
        self.model_lock = threading.Lock()
        self.is_listening = False
        self.audio_buffer = collections.deque(maxlen=int(config.SAMPLE_RATE * 2.2))
        self.executor = threading.Thread(target=self._wake_word_loop, daemon=True)
        self.executor.start()
        pygame.mixer.init()

    def _wake_word_loop(self):
        def audio_callback(indata, frames, time, status):
            if status:
                return
            try:
                self.audio_buffer.extend(indata.copy())
            except OverflowError:
                pass

        with sd.InputStream(samplerate=config.SAMPLE_RATE, channels=1, dtype='float32', callback=audio_callback):
            while True:
                if not self.is_listening:
                    audio_data = np.array(list(self.audio_buffer))
                    if len(audio_data) > 0:
                        rms = np.sqrt(np.mean(audio_data**2))
                        if rms > config.WAKE_RMS_THRESHOLD:
                            with self.model_lock:
                                segments, _ = self.model.transcribe(
                                    audio_data, 
                                    language="en",
                                    initial_prompt="Hey Cherry, open Comet browser, Brave, Chrome, YouTube, WhatsApp, Downloads, Calculator, Notepad, Private Party song, Lohith, Srikant, GITAM."
                                )
                            text = " ".join([segment.text for segment in segments]).lower().strip()
                            
                            # Filter hallucinations
                            hallucinations = ["see you in the next video", "thank you for watching", "subscribe"]
                            if any(h in text for h in hallucinations):
                                continue
                                
                            if any(variant in text for variant in config.WAKE_VARIANTS):
                                winsound.Beep(880, 140)
                                self._record_command()
                threading.Event().wait(0.1)

    def _record_command(self):
        self.is_listening = True
        audio_data = []
        silence_counter = 0
        
        def callback(indata, frames, time, status):
            audio_data.append(indata.copy())

        with sd.InputStream(samplerate=config.SAMPLE_RATE, channels=1, dtype='float32', callback=callback):
            while self.is_listening:
                threading.Event().wait(0.1)
                chunk = np.array(audio_data[-1]) if audio_data else np.array([])
                if len(chunk) > 0 and np.sqrt(np.mean(chunk**2)) < config.WAKE_RMS_THRESHOLD:
                    silence_counter += 0.1
                else:
                    silence_counter = 0
                    
                if silence_counter >= config.SILENCE_DURATION:
                    break
                    
        self.is_listening = False
        full_audio = np.concatenate(audio_data, axis=0)
        
        with self.model_lock:
            segments, _ = self.model.transcribe(full_audio, language="en")
        text = " ".join([segment.text for segment in segments]).strip()
        
        if text:
            self.command_queue.put(text)

    def trigger_wake(self):
        winsound.Beep(880, 140)
        self._record_command()

    def stop_listening(self):
        self.is_listening = False

    def speak(self, text):
        try:
            asyncio.run(self._edge_tts_speak(text))
        except Exception:
            self._powershell_fallback(text)

    async def _edge_tts_speak(self, text):
        communicate = edge_tts.Communicate(text, voice=config.TTS_VOICE, rate=config.TTS_RATE, pitch=config.TTS_PITCH)
        temp_file = r"D:\Cherry\temp_tts.mp3"
        await communicate.save(temp_file)
        pygame.mixer.music.load(temp_file)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            threading.Event().wait(0.1)

    def _powershell_fallback(self, text):
        safe_text = text.replace("'", "''")
        script = f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{safe_text}')"
        subprocess.run(["powershell", "-Command", script], creationflags=subprocess.CREATE_NO_WINDOW)