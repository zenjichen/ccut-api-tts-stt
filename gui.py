import os
import sys
import json
import time
import threading
import ctypes
import shutil
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox
from types import SimpleNamespace
import customtkinter as ctk
import requests

# Set theme and color
ctk.set_appearance_mode("System")  # Modes: "System", "Dark", "Light"
ctk.set_default_color_theme("blue")  # Themes: "blue", "green", "dark-blue"

# Import capcut client functions
try:
    import capcut_common_task_client as client
except ImportError:
    messagebox.showerror("Lỗi", "Không tìm thấy file capcut_common_task_client.py trong thư mục!")
    sys.exit(1)

class WindowsMciAudioPlayer:
    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Audio preview controls currently require Windows.")
        self.alias = f"capcut_tts_{int(time.time() * 1000)}"
        self.is_open = False

    def _send(self, command, return_length=0):
        buffer = ctypes.create_unicode_buffer(return_length) if return_length else None
        error = ctypes.windll.winmm.mciSendStringW(command, buffer, return_length, None)
        if error:
            err_buf = ctypes.create_unicode_buffer(255)
            ctypes.windll.winmm.mciGetErrorStringW(error, err_buf, 255)
            raise RuntimeError(err_buf.value or f"MCI error {error}")
        return buffer.value if buffer else ""

    def open(self, file_path):
        self.close()
        self._send(f'open "{file_path}" type mpegvideo alias {self.alias}')
        self._send(f"set {self.alias} time format milliseconds")
        self.is_open = True

    def close(self):
        if self.is_open:
            try:
                self._send(f"close {self.alias}")
            finally:
                self.is_open = False

    def play(self):
        self._send(f"play {self.alias}")

    def play_from(self, position_ms):
        self._send(f"play {self.alias} from {max(0, int(position_ms))}")

    def pause(self):
        self._send(f"pause {self.alias}")

    def stop(self):
        self._send(f"stop {self.alias}")
        self.seek(0)

    def seek(self, position_ms):
        position_ms = max(0, int(position_ms))
        try:
            self._send(f"seek {self.alias} to {position_ms}")
        except RuntimeError:
            self.play_from(position_ms)
            self.pause()

    def status(self, field):
        value = self._send(f"status {self.alias} {field}", 128).strip()
        return value

    def mode(self):
        return self.status("mode").lower()

    def duration(self):
        value = self.status("length")
        return int(value) if value.isdigit() else 0

    def position(self):
        value = self.status("position")
        return int(value) if value.isdigit() else 0

    def set_volume(self, percent):
        volume = max(0, min(100, int(float(percent)))) * 10
        self._send(f"setaudio {self.alias} volume to {volume}")


class CapCutGUI(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("CapCut TTS & STT Tool - Premium GUI")
        self.geometry("900x700")
        self.minsize(800, 600)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self._main_thread_id = threading.get_ident()
        self.audio_player = None
        self.last_audio_url = None
        self.last_audio_file = None
        self.last_audio_is_temp = False
        self.audio_duration_ms = 0
        self._player_after_id = None
        self._player_updating_seek = False
        self.volume_supported = True

        # Device config setup
        self.device = client.DEFAULT_DEVICE.copy()
        # Randomize default device ID to avoid "shark block only" WAF filter
        if self.device.get("device_id") == "7647183892936328721":
            self.randomize_device_ids(quiet=True)
        
        # Load voices
        self.voices = []
        self.load_voices_data()

        # UI Setup
        self.create_widgets()

    def load_voices_data(self):
        try:
            with open("Voice.json", "r", encoding="utf-8") as f:
                self.voices = json.load(f)
        except Exception as e:
            print(f"Error loading Voice.json: {e}")
            # Fallback
            self.voices = [
                {
                    "lan": "vi",
                    "lang": "vi-VN",
                    "voice_type": "BV074_streaming",
                    "display_name": "Cô Gái Hoạt Ngôn",
                    "resource_id": "7102355709945188865"
                }
            ]

    def create_widgets(self):
        # Create Tabview
        self.tabview = ctk.CTkTabview(self, width=880, height=680)
        self.tabview.pack(padx=10, pady=10, fill="both", expand=True)

        self.tab_tts = self.tabview.add("Chuyển văn bản thành giọng nói (TTS)")
        self.tab_stt = self.tabview.add("Chuyển giọng nói thành văn bản (STT)")
        self.tab_config = self.tabview.add("Cấu hình thiết bị")

        self.setup_tts_tab()
        self.setup_stt_tab()
        self.setup_config_tab()

    # ==================== TTS TAB ====================
    def setup_tts_tab(self):
        # Left Panel (Inputs)
        self.tts_left_panel = ctk.CTkFrame(self.tab_tts)
        self.tts_left_panel.pack(side="left", padx=10, pady=10, fill="both", expand=True)

        # Right Panel (Logs & Output)
        self.tts_right_panel = ctk.CTkFrame(self.tab_tts, width=350)
        self.tts_right_panel.pack(side="right", padx=10, pady=10, fill="both")

        # Text input label
        self.lbl_text = ctk.CTkLabel(self.tts_left_panel, text="Nhập văn bản cần đọc:", font=ctk.CTkFont(weight="bold"))
        self.lbl_text.pack(anchor="w", padx=15, pady=(15, 5))

        # Text input box
        self.txt_tts_input = ctk.CTkTextbox(self.tts_left_panel, height=200)
        self.txt_tts_input.pack(padx=15, pady=5, fill="both", expand=True)
        self.txt_tts_input.insert("1.0", "Xin chào! Đây là công cụ chuyển đổi văn bản thành giọng nói tự động của CapCut.")

        # Voice selection group
        self.voice_group = ctk.CTkFrame(self.tts_left_panel)
        self.voice_group.pack(padx=15, pady=10, fill="x")

        self.lbl_lang = ctk.CTkLabel(self.voice_group, text="Ngôn ngữ:")
        self.lbl_lang.grid(row=0, column=0, padx=10, pady=10, sticky="w")

        # Get unique language codes
        lang_list = sorted(list(set([v["lan"] for v in self.voices])))
        self.combo_lang = ctk.CTkComboBox(self.voice_group, values=lang_list, command=self.on_lang_changed)
        self.combo_lang.grid(row=0, column=1, padx=10, pady=10, sticky="w")
        if "vi" in lang_list:
            self.combo_lang.set("vi")
        elif lang_list:
            self.combo_lang.set(lang_list[0])

        self.lbl_voice = ctk.CTkLabel(self.voice_group, text="Giọng đọc:")
        self.lbl_voice.grid(row=0, column=2, padx=10, pady=10, sticky="w")

        self.combo_voice = ctk.CTkComboBox(self.voice_group, width=250)
        self.combo_voice.grid(row=0, column=3, padx=10, pady=10, sticky="w")

        # Speech rate slider
        self.rate_group = ctk.CTkFrame(self.tts_left_panel)
        self.rate_group.pack(padx=15, pady=5, fill="x")

        self.lbl_rate = ctk.CTkLabel(self.rate_group, text="Tốc độ đọc: 1.0x")
        self.lbl_rate.pack(side="left", padx=10, pady=10)

        self.slider_rate = ctk.CTkSlider(self.rate_group, from_=0.5, to=2.0, number_of_steps=15, command=self.on_rate_slider)
        self.slider_rate.set(1.0)
        self.slider_rate.pack(side="left", fill="x", expand=True, padx=10, pady=10)

        # Options group (e.g. Bypass Shark Block)
        self.tts_opt_group = ctk.CTkFrame(self.tts_left_panel)
        self.tts_opt_group.pack(padx=15, pady=5, fill="x")

        self.check_bypass_shark = ctk.CTkCheckBox(self.tts_opt_group, text="Bypass Shark Block (Ẩn appid header)")
        self.check_bypass_shark.pack(side="left", padx=10, pady=10)
        self.check_bypass_shark.select()

        # Action button
        self.btn_tts_generate = ctk.CTkButton(self.tts_left_panel, text="Bắt đầu chuyển đổi (TTS)", height=40, font=ctk.CTkFont(size=15, weight="bold"), command=self.start_tts_thread)
        self.btn_tts_generate.pack(padx=15, pady=15, fill="x")

        # Right Panel components
        self.lbl_tts_log = ctk.CTkLabel(self.tts_right_panel, text="Nhật ký hoạt động:", font=ctk.CTkFont(weight="bold"))
        self.lbl_tts_log.pack(anchor="w", padx=15, pady=(15, 5))

        self.txt_tts_log = ctk.CTkTextbox(self.tts_right_panel, width=320, height=270)
        self.txt_tts_log.pack(padx=15, pady=5, fill="both", expand=True)

        self.tts_player_frame = ctk.CTkFrame(self.tts_right_panel)
        self.tts_player_frame.pack(padx=15, pady=10, fill="x")

        self.lbl_player_status = ctk.CTkLabel(self.tts_player_frame, text="Chưa có audio để nghe thử", anchor="w")
        self.lbl_player_status.pack(padx=10, pady=(10, 2), fill="x")

        self.slider_audio_pos = ctk.CTkSlider(self.tts_player_frame, from_=0, to=1000, command=self.seek_preview_audio)
        self.slider_audio_pos.set(0)
        self.slider_audio_pos.configure(state="disabled")
        self.slider_audio_pos.pack(padx=10, pady=(2, 2), fill="x")

        self.lbl_audio_time = ctk.CTkLabel(self.tts_player_frame, text="00:00 / 00:00")
        self.lbl_audio_time.pack(padx=10, pady=(0, 6), anchor="e")

        self.player_buttons_frame = ctk.CTkFrame(self.tts_player_frame, fg_color="transparent")
        self.player_buttons_frame.pack(padx=10, pady=(0, 8), fill="x")

        self.btn_play_audio = ctk.CTkButton(self.player_buttons_frame, text="Play", width=70, state="disabled", command=self.toggle_preview_audio)
        self.btn_play_audio.pack(side="left", padx=(0, 6))

        self.btn_stop_audio = ctk.CTkButton(self.player_buttons_frame, text="Stop", width=70, state="disabled", command=self.stop_preview_audio)
        self.btn_stop_audio.pack(side="left", padx=6)

        self.btn_save_audio = ctk.CTkButton(self.player_buttons_frame, text="Lưu file", width=90, state="disabled", command=self.save_preview_audio)
        self.btn_save_audio.pack(side="right", padx=(6, 0))

        self.volume_frame = ctk.CTkFrame(self.tts_player_frame, fg_color="transparent")
        self.volume_frame.pack(padx=10, pady=(0, 10), fill="x")

        self.lbl_volume = ctk.CTkLabel(self.volume_frame, text="Volume")
        self.lbl_volume.pack(side="left", padx=(0, 8))

        self.slider_volume = ctk.CTkSlider(self.volume_frame, from_=0, to=100, command=self.set_preview_volume)
        self.slider_volume.set(80)
        self.slider_volume.configure(state="disabled")
        self.slider_volume.pack(side="left", fill="x", expand=True)

        # Initialize voice list
        self.on_lang_changed(self.combo_lang.get())

    def on_lang_changed(self, lang):
        filtered_voices = [v for v in self.voices if v["lan"] == lang]
        voice_names = [v["display_name"] for v in filtered_voices]
        self.combo_voice.configure(values=voice_names)
        if voice_names:
            self.combo_voice.set(voice_names[0])
        else:
            self.combo_voice.set("")

    def on_rate_slider(self, val):
        self.lbl_rate.configure(text=f"Tốc độ đọc: {val:.2f}x")

    def run_on_ui_thread(self, callback, *args, **kwargs):
        if threading.get_ident() == self._main_thread_id:
            return callback(*args, **kwargs)
        self.after(0, lambda: callback(*args, **kwargs))
        return None

    def log_tts(self, text):
        if threading.get_ident() != self._main_thread_id:
            self.run_on_ui_thread(self.log_tts, text)
            return
        self.txt_tts_log.insert("end", f"{text}\n")
        self.txt_tts_log.see("end")

    @staticmethod
    def _is_http_url(value):
        return isinstance(value, str) and value.startswith(("http://", "https://"))

    @classmethod
    def _extract_tts_audio_url(cls, *nodes):
        url_keys = ("speech_url", "audio_url", "download_url", "play_url", "file_url", "url")

        def walk(node):
            if isinstance(node, dict):
                for key in url_keys:
                    value = node.get(key)
                    if cls._is_http_url(value):
                        return value
                for value in node.values():
                    found = walk(value)
                    if found:
                        return found
            elif isinstance(node, list):
                for item in node:
                    found = walk(item)
                    if found:
                        return found
            return None

        for node in nodes:
            found = walk(node)
            if found:
                return found
        return None

    @staticmethod
    def _describe_tts_payload(payload):
        if not payload:
            return "payload empty"
        if not isinstance(payload, dict):
            return f"payload type: {type(payload).__name__}"

        parts = ["payload keys: " + ", ".join(payload.keys())]
        audio_subtitles = payload.get("audio_subtitles")
        if isinstance(audio_subtitles, list) and audio_subtitles:
            first_item = audio_subtitles[0]
            if isinstance(first_item, dict):
                parts.append("audio_subtitles[0] keys: " + ", ".join(first_item.keys()))
        return "; ".join(parts)

    @staticmethod
    def _describe_failed_task(task):
        detail_parts = []
        for key in ("err_code", "err_msg", "detail_info", "failed_node_key"):
            value = task.get(key)
            if value not in (None, ""):
                detail_parts.append(f"{key}={value}")
        return ", ".join(detail_parts) if detail_parts else "không có thông tin lỗi chi tiết"

    def start_tts_thread(self):
        text = self.txt_tts_input.get("1.0", "end-1c").strip()
        if not text:
            messagebox.showwarning("Cảnh báo", "Vui lòng nhập văn bản!")
            return
        
        selected_lang = self.combo_lang.get()
        selected_voice_name = self.combo_voice.get()
        
        # Find matching voice object
        voice_obj = next((v for v in self.voices if v["lan"] == selected_lang and v["display_name"] == selected_voice_name), None)
        if not voice_obj:
            messagebox.showerror("Lỗi", "Không tìm thấy thông tin giọng đọc!")
            return

        self.btn_tts_generate.configure(state="disabled")
        self.reset_preview_audio(remove_temp=True)
        self.txt_tts_log.delete("1.0", "end")
        
        rate = f"{self.slider_rate.get():.2f}"
        bypass_shark = bool(self.check_bypass_shark.get())
        
        t = threading.Thread(target=self.run_tts_process, args=(text, voice_obj["voice_type"], voice_obj["resource_id"], rate, bypass_shark))
        t.daemon = True
        t.start()

    def run_tts_process(self, text, voice_type, resource_id, rate, bypass_shark):
        try:
            self.log_tts("Đang chuẩn bị payload...")
            self.log_tts(f"Voice: {voice_type} | resource_id: {resource_id}")
            
            # Build arguments mimicking argparse
            args_obj = SimpleNamespace(
                mode="tts-new",
                text=[text],
                text_file=None,
                voice=voice_type,
                resource_id=resource_id,
                rate=rate,
                device_json=None,
                use_appid=not bypass_shark
            )

            # Temporarily override default device if customized in Config Tab
            original_device = client.DEFAULT_DEVICE
            client.DEFAULT_DEVICE = self.device

            url, headers, body_text = client.build_request(args_obj)
            
            self.log_tts("Gửi yêu cầu tạo task TTS lên CapCut...")
            resp = requests.post(url, headers=headers, data=body_text.encode("utf-8"), timeout=60)
            
            if resp.status_code != 200:
                self.log_tts(f"Yêu cầu thất bại (HTTP {resp.status_code}): {resp.text}")
                raise Exception("API status non-200")
            
            data = resp.json()
            self.log_tts(f"Server trả về: {json.dumps(data, ensure_ascii=False)}")
            
            tasks = data.get("data", {}).get("tasks", [])
            if not tasks:
                raise Exception("Không tìm thấy task trong response.")
                
            task = tasks[0]
            task_id = task["id"]
            token = task["token"]
            
            self.log_tts(f"Đã tạo Task ID: {task_id}")
            self.log_tts("Bắt đầu hàng đợi kiểm tra trạng thái task...")
            
            # Polling loop
            max_attempts = 30
            completed = False
            for i in range(max_attempts):
                self.log_tts(f"Kiểm tra lần {i+1}...")
                
                q_args = SimpleNamespace(
                    mode="tts-query",
                    task_id=task_id,
                    token=token,
                    bind_id="",
                    device_json=None,
                    use_appid=not bypass_shark
                )

                q_url, q_headers, q_body = client.build_request(q_args)
                q_resp = requests.post(q_url, headers=q_headers, data=q_body.encode("utf-8"), timeout=60)
                
                if q_resp.status_code == 200:
                    q_data = q_resp.json()
                    q_task = q_data.get("data", {}).get("tasks", [{}])[0]
                    status = q_task.get("status", "")
                    self.log_tts(f"Trạng thái hiện tại: {status}")
                    
                    if status in {"success", "succeed"}:
                        payload_str = q_task.get("payload", "")
                        try:
                            payload = json.loads(payload_str) if payload_str else {}
                        except json.JSONDecodeError as exc:
                            self.log_tts(f"Khong doc duoc payload JSON: {exc}")
                            payload = {}
                        audio_url = self._extract_tts_audio_url(q_task, payload)
                        
                        if audio_url:
                            self.log_tts("Tạo âm thanh thành công. Đang chuẩn bị nghe thử...")
                            self.prepare_preview_audio(audio_url)
                            completed = True
                            break
                        else:
                            detail = self._describe_tts_payload(payload)
                            self.log_tts(f"Task succeed but no audio URL found ({detail}).")
                    elif status in {"failed", "fail"}:
                        detail = self._describe_failed_task(q_task)
                        self.log_tts(f"Task bị báo lỗi từ server CapCut: {detail}")
                        if q_task.get("err_msg") == "TTSInvalidSpeaker":
                            self.log_tts("Giọng đọc này hiện không hợp lệ với CapCut. Hãy thử chọn giọng khác hoặc cập nhật Voice.json.")
                        completed = True
                        break
                else:
                    self.log_tts(f"Kiểm tra thất bại (HTTP {q_resp.status_code})")
                
                time.sleep(2)
            
            if not completed:
                self.log_tts("Quá trình chuyển đổi quá thời gian hoặc thất bại.")
                
            # Restore original device
            client.DEFAULT_DEVICE = original_device
            
        except Exception as e:
            self.log_tts(f"Lỗi hệ thống: {e}")
            self.run_on_ui_thread(messagebox.showerror, "Lỗi", f"Xảy ra lỗi trong quá trình xử lý:\n{e}")
        finally:
            self.run_on_ui_thread(self.btn_tts_generate.configure, state="normal")

    @staticmethod
    def format_audio_time(position_ms):
        total_seconds = max(0, int(position_ms or 0)) // 1000
        minutes, seconds = divmod(total_seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"

    def set_preview_controls_state(self, enabled):
        state = "normal" if enabled else "disabled"
        self.btn_play_audio.configure(state=state)
        self.btn_stop_audio.configure(state=state)
        self.btn_save_audio.configure(state=state)
        self.slider_audio_pos.configure(state=state)
        self.slider_volume.configure(state=state if self.volume_supported else "disabled")

    def reset_preview_audio(self, remove_temp=False):
        if self._player_after_id is not None:
            try:
                self.after_cancel(self._player_after_id)
            except Exception:
                pass
            self._player_after_id = None

        if self.audio_player is not None:
            try:
                self.audio_player.close()
            except Exception:
                pass
            self.audio_player = None

        if remove_temp and self.last_audio_is_temp and self.last_audio_file:
            try:
                os.remove(self.last_audio_file)
            except OSError:
                pass

        self.last_audio_file = None
        self.last_audio_url = None
        self.last_audio_is_temp = False
        self.audio_duration_ms = 0
        self.volume_supported = True
        self._player_updating_seek = True
        self.slider_audio_pos.configure(from_=0, to=1000)
        self.slider_audio_pos.set(0)
        self._player_updating_seek = False
        self.lbl_audio_time.configure(text="00:00 / 00:00")
        self.lbl_player_status.configure(text="Chưa có audio để nghe thử")
        self.btn_play_audio.configure(text="Play")
        self.set_preview_controls_state(False)

    def prepare_preview_audio(self, url):
        self.last_audio_url = url
        try:
            temp_path = self.download_audio_to_temp(url)
            self.run_on_ui_thread(self.load_preview_audio, temp_path, url)
        except Exception as e:
            self.log_tts(f"Không thể chuẩn bị nghe thử: {e}")

    def download_audio_to_temp(self, url):
        response = requests.get(url, stream=True, timeout=60)
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")

        fd, temp_path = tempfile.mkstemp(prefix="capcut_tts_preview_", suffix=".mp3")
        try:
            with os.fdopen(fd, "wb") as fp:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        fp.write(chunk)
            return temp_path
        except Exception:
            try:
                os.remove(temp_path)
            except OSError:
                pass
            raise

    def load_preview_audio(self, file_path, url):
        self.reset_preview_audio(remove_temp=True)
        self.last_audio_file = file_path
        self.last_audio_url = url
        self.last_audio_is_temp = True

        try:
            self.audio_player = WindowsMciAudioPlayer()
            self.audio_player.open(file_path)
            self.audio_duration_ms = max(0, self.audio_player.duration())
        except Exception as e:
            self.audio_player = None
            self.btn_save_audio.configure(state="normal")
            self.lbl_player_status.configure(text="Không mở được player, vẫn có thể lưu file")
            self.log_tts(f"Không mở được trình nghe thử: {e}")
            return

        try:
            self.audio_player.set_volume(self.slider_volume.get())
        except Exception:
            self.volume_supported = False
            self.log_tts("Driver audio Windows không hỗ trợ chỉnh volume trong app; vẫn có thể Play/Pause/Stop bình thường.")

        duration = max(self.audio_duration_ms, 1000)
        self._player_updating_seek = True
        self.slider_audio_pos.configure(from_=0, to=duration)
        self.slider_audio_pos.set(0)
        self._player_updating_seek = False
        self.lbl_audio_time.configure(text=f"00:00 / {self.format_audio_time(self.audio_duration_ms)}")
        self.lbl_player_status.configure(text="Sẵn sàng nghe thử")
        self.btn_play_audio.configure(text="Play")
        self.set_preview_controls_state(True)
        self.log_tts("Đã sẵn sàng nghe thử. Bấm Play để phát, hoặc Lưu file nếu muốn tải về.")

    def update_player_position_display(self, position_ms):
        duration = max(self.audio_duration_ms, 0)
        slider_to = max(duration, 1000)
        shown_position = max(0, min(int(position_ms or 0), slider_to))
        self._player_updating_seek = True
        self.slider_audio_pos.set(shown_position)
        self._player_updating_seek = False
        self.lbl_audio_time.configure(
            text=f"{self.format_audio_time(shown_position)} / {self.format_audio_time(duration)}"
        )

    def schedule_player_update(self):
        if self._player_after_id is None:
            self._player_after_id = self.after(300, self.update_player_position)

    def update_player_position(self):
        self._player_after_id = None
        if self.audio_player is None:
            return
        try:
            position = self.audio_player.position()
            mode = self.audio_player.mode()
            self.update_player_position_display(position)
            if mode == "playing":
                self.schedule_player_update()
            else:
                if self.audio_duration_ms and position >= self.audio_duration_ms - 250:
                    self.btn_play_audio.configure(text="Play")
                    self.lbl_player_status.configure(text="Đã phát xong")
                elif mode == "paused":
                    self.lbl_player_status.configure(text="Tạm dừng")
        except Exception as e:
            self.log_tts(f"Lỗi cập nhật player: {e}")

    def toggle_preview_audio(self):
        if self.audio_player is None or not self.last_audio_file:
            messagebox.showwarning("Cảnh báo", "Chưa có audio để nghe thử.")
            return

        try:
            mode = self.audio_player.mode()
            if mode == "playing":
                self.audio_player.pause()
                self.btn_play_audio.configure(text="Play")
                self.lbl_player_status.configure(text="Tạm dừng")
                return

            position = self.audio_player.position()
            if self.audio_duration_ms and position >= self.audio_duration_ms - 250:
                self.audio_player.seek(0)
                self.update_player_position_display(0)

            self.audio_player.play()
            self.btn_play_audio.configure(text="Pause")
            self.lbl_player_status.configure(text="Đang phát")
            self.schedule_player_update()
        except Exception as e:
            messagebox.showerror("Lỗi", f"Không thể phát audio:\n{e}")

    def stop_preview_audio(self):
        if self.audio_player is None:
            return
        try:
            self.audio_player.stop()
            self.btn_play_audio.configure(text="Play")
            self.lbl_player_status.configure(text="Đã dừng")
            self.update_player_position_display(0)
        except Exception as e:
            self.log_tts(f"Lỗi khi dừng audio: {e}")

    def seek_preview_audio(self, value):
        if self._player_updating_seek or self.audio_player is None:
            return
        try:
            was_playing = self.audio_player.mode() == "playing"
            self.audio_player.seek(float(value))
            if was_playing:
                self.audio_player.play()
            self.update_player_position_display(value)
            if was_playing:
                self.schedule_player_update()
        except Exception as e:
            self.log_tts(f"Lỗi khi tua audio: {e}")

    def set_preview_volume(self, value):
        if self.audio_player is None or not self.volume_supported:
            return
        try:
            self.audio_player.set_volume(value)
        except Exception:
            self.volume_supported = False
            self.slider_volume.configure(state="disabled")
            self.log_tts("Driver audio Windows không hỗ trợ chỉnh volume trong app.")

    def save_preview_audio(self):
        if not self.last_audio_file or not os.path.exists(self.last_audio_file):
            messagebox.showwarning("Cảnh báo", "Chưa có audio để lưu.")
            return

        save_path = filedialog.asksaveasfilename(
            defaultextension=".mp3",
            filetypes=[("MP3 Audio", "*.mp3")],
            title="Lưu file âm thanh",
            initialfile=f"tts_{int(time.time())}.mp3",
        )
        if not save_path:
            return

        try:
            shutil.copyfile(self.last_audio_file, save_path)
            self.log_tts(f"Đã lưu âm thanh tại: {save_path}")
        except Exception as e:
            messagebox.showerror("Lỗi", f"Không thể lưu file âm thanh:\n{e}")

    def on_close(self):
        self.reset_preview_audio(remove_temp=True)
        self.destroy()


    # ==================== STT TAB ====================
    def setup_stt_tab(self):
        # Left Panel (Inputs)
        self.stt_left_panel = ctk.CTkFrame(self.tab_stt)
        self.stt_left_panel.pack(side="left", padx=10, pady=10, fill="both", expand=True)

        # Right Panel (Logs & Output)
        self.stt_right_panel = ctk.CTkFrame(self.tab_stt, width=350)
        self.stt_right_panel.pack(side="right", padx=10, pady=10, fill="both")

        # Audio Selector group
        self.stt_file_group = ctk.CTkFrame(self.stt_left_panel)
        self.stt_file_group.pack(padx=15, pady=15, fill="x")

        self.lbl_stt_file = ctk.CTkLabel(self.stt_file_group, text="File âm thanh/video:")
        self.lbl_stt_file.pack(anchor="w", padx=10, pady=(10, 2))

        self.entry_stt_file = ctk.CTkEntry(self.stt_file_group, placeholder_text="Chọn file MP3, M4A, MP4...")
        self.entry_stt_file.pack(side="left", fill="x", expand=True, padx=(10, 5), pady=(0, 10))

        self.btn_browse_stt = ctk.CTkButton(self.stt_file_group, text="Chọn File", width=80, command=self.browse_stt_file)
        self.btn_browse_stt.pack(side="right", padx=(5, 10), pady=(0, 10))

        # STT Parameters group
        self.stt_param_group = ctk.CTkFrame(self.stt_left_panel)
        self.stt_param_group.pack(padx=15, pady=10, fill="x")

        self.lbl_stt_lang = ctk.CTkLabel(self.stt_param_group, text="Ngôn ngữ nguồn:")
        self.lbl_stt_lang.grid(row=0, column=0, padx=10, pady=10, sticky="w")

        self.combo_stt_lang = ctk.CTkComboBox(self.stt_param_group, values=["vi-VN", "zh-CN", "en-US", "ja-JP", "th-TH", "id-ID", "es-ES", "de-DE", "fr-FR", "pt-BR"])
        self.combo_stt_lang.grid(row=0, column=1, padx=10, pady=10, sticky="w")
        self.combo_stt_lang.set("vi-VN")

        self.check_stt_trans = ctk.CTkCheckBox(self.stt_param_group, text="Dịch phụ đề sang:", command=self.toggle_stt_translation)
        self.check_stt_trans.grid(row=1, column=0, padx=10, pady=10, sticky="w")

        self.combo_stt_trans_lang = ctk.CTkComboBox(self.stt_param_group, values=["vi-VN", "zh-CN", "en-US", "ja-JP"], state="disabled")
        self.combo_stt_trans_lang.grid(row=1, column=1, padx=10, pady=10, sticky="w")
        self.combo_stt_trans_lang.set("vi-VN")

        # Action button
        self.btn_stt_generate = ctk.CTkButton(self.stt_left_panel, text="Bắt đầu nhận diện (STT)", height=40, font=ctk.CTkFont(size=15, weight="bold"), command=self.start_stt_thread)
        self.btn_stt_generate.pack(padx=15, pady=15, fill="x")

        # Transcription result text area
        self.lbl_stt_result = ctk.CTkLabel(self.stt_left_panel, text="Kết quả phụ đề nhận diện:", font=ctk.CTkFont(weight="bold"))
        self.lbl_stt_result.pack(anchor="w", padx=15, pady=(10, 2))

        self.txt_stt_result = ctk.CTkTextbox(self.stt_left_panel, height=150)
        self.txt_stt_result.pack(padx=15, pady=5, fill="both", expand=True)

        self.btn_save_srt = ctk.CTkButton(self.stt_left_panel, text="Xuất phụ đề ra file SRT", state="disabled", fg_color="green", hover_color="darkgreen", command=self.save_srt_file)
        self.btn_save_srt.pack(padx=15, pady=(5, 15))

        # Right Panel components (Logs)
        self.lbl_stt_log = ctk.CTkLabel(self.stt_right_panel, text="Nhật ký hoạt động:", font=ctk.CTkFont(weight="bold"))
        self.lbl_stt_log.pack(anchor="w", padx=15, pady=(15, 5))

        self.txt_stt_log = ctk.CTkTextbox(self.stt_right_panel, width=320, height=450)
        self.txt_stt_log.pack(padx=15, pady=5, fill="both", expand=True)
        
        self.last_srt_content = ""

    def browse_stt_file(self):
        file_path = filedialog.askopenfilename(
            filetypes=[("Media Files", "*.mp3 *.m4a *.mp4 *.wav *.aac"), ("All Files", "*.*")]
        )
        if file_path:
            self.entry_stt_file.delete(0, "end")
            self.entry_stt_file.insert(0, file_path)

    def toggle_stt_translation(self):
        if self.check_stt_trans.get():
            self.combo_stt_trans_lang.configure(state="normal")
        else:
            self.combo_stt_trans_lang.configure(state="disabled")

    def log_stt(self, text):
        self.txt_stt_log.insert("end", f"{text}\n")
        self.txt_stt_log.see("end")

    def start_stt_thread(self):
        file_path = self.entry_stt_file.get().strip()
        if not file_path or not os.path.exists(file_path):
            messagebox.showwarning("Cảnh báo", "Vui lòng chọn file âm thanh/video hợp lệ!")
            return

        self.btn_stt_generate.configure(state="disabled")
        self.btn_save_srt.configure(state="disabled")
        self.txt_stt_log.delete("1.0", "end")
        self.txt_stt_result.delete("1.0", "end")

        lang = self.combo_stt_lang.get()
        use_trans = bool(self.check_stt_trans.get())
        trans_lang = self.combo_stt_trans_lang.get() if use_trans else "vi-VN"

        t = threading.Thread(target=self.run_stt_process, args=(file_path, lang, use_trans, trans_lang))
        t.daemon = True
        t.start()

    def run_stt_process(self, file_path, lang, use_trans, trans_lang):
        try:
            # Step 1: Upload file
            self.log_stt(f"Bắt đầu upload file: {os.path.basename(file_path)}")
            self.log_stt("Đang yêu cầu VOD credentials và thực hiện upload...")
            
            # Perform upload_audio_file from client
            upload_info = client.upload_audio_file(file_path, self.device)
            self.log_stt(f"Upload thành công! Vid: {upload_info['vid']}")
            self.log_stt(f"Thông tin file: {json.dumps(upload_info, ensure_ascii=False)}")
            
            # Step 2: Create STT task
            self.log_stt("Đang gửi yêu cầu khởi tạo task dịch phụ đề (STT)...")
            
            args_obj = SimpleNamespace(
                mode="stt-new",
                audio_vid=upload_info["vid"],
                audio_md5=upload_info["md5"],
                duration_ms=upload_info["duration_ms"],
                language=lang,
                translation_language=trans_lang,
                use_translation=use_trans,
                device_json=None
            )

            # Temporarily override default device
            original_device = client.DEFAULT_DEVICE
            client.DEFAULT_DEVICE = self.device

            url, headers, body_text = client.build_request(args_obj)
            resp = requests.post(url, headers=headers, data=body_text.encode("utf-8"), timeout=60)
            
            if resp.status_code != 200:
                self.log_stt(f"Yêu cầu tạo task thất bại (HTTP {resp.status_code})")
                raise Exception("STT task init non-200")

            data = resp.json()
            tasks = data.get("data", {}).get("tasks", [])
            if not tasks:
                raise Exception("Không nhận được thông tin task STT")

            task_id = tasks[0]["id"]
            token = tasks[0]["token"]
            self.log_stt(f"Đã tạo Task ID: {task_id}")
            self.log_stt("Đang chờ xử lý phụ đề từ máy chủ CapCut...")

            # Polling loop
            completed = False
            max_attempts = 40
            for i in range(max_attempts):
                self.log_stt(f"Kiểm tra lần {i+1}...")
                
                q_args = SimpleNamespace(
                    mode="stt-query",
                    task_id=task_id,
                    token=token,
                    bind_id="",
                    device_json=None
                )

                q_url, q_headers, q_body = client.build_request(q_args)
                q_resp = requests.post(q_url, headers=q_headers, data=q_body.encode("utf-8"), timeout=60)
                
                if q_resp.status_code == 200:
                    q_data = q_resp.json()
                    q_task = q_data.get("data", {}).get("tasks", [{}])[0]
                    status = q_task.get("status", "")
                    self.log_stt(f"Trạng thái: {status}")
                    
                    if status in {"success", "succeed"}:
                        payload_str = q_task.get("payload", "")
                        if payload_str:
                            payload = json.loads(payload_str)
                            self.parse_and_display_subtitles(payload)
                            completed = True
                            break
                        else:
                            self.log_stt("Task báo thành công nhưng payload rỗng!")
                    elif status in {"failed", "fail"}:
                        self.log_stt("Task bị báo lỗi thất bại từ CapCut.")
                        break
                else:
                    self.log_stt(f"Kiểm tra thất bại (HTTP {q_resp.status_code})")
                
                time.sleep(3)

            if not completed:
                self.log_stt("Không thể lấy kết quả phụ đề (Timeout hoặc lỗi).")
            
            client.DEFAULT_DEVICE = original_device

        except Exception as e:
            self.log_stt(f"Lỗi: {e}")
            messagebox.showerror("Lỗi", f"Xảy ra lỗi trong quá trình chạy STT:\n{e}")
        finally:
            self.btn_stt_generate.configure(state="normal")

    def parse_and_display_subtitles(self, payload):
        utterances = payload.get("utterances", [])
        if not utterances:
            self.txt_stt_result.insert("1.0", "Không nhận diện được giọng nói hoặc không có từ nào.")
            return

        self.log_stt(f"Tìm thấy {len(utterances)} phân đoạn phụ đề.")
        
        # Display text representation
        text_lines = []
        srt_blocks = []
        
        for idx, item in enumerate(utterances):
            start = item["start_time"]
            end = item["end_time"]
            text = item["text"]
            
            # Format display
            text_lines.append(f"[{self.format_ms(start)} -> {self.format_ms(end)}] {text}")
            
            # Build SRT block
            srt_blocks.append(f"{idx + 1}\n{self.format_srt_time(start)} --> {self.format_srt_time(end)}\n{text}\n")

        self.txt_stt_result.insert("1.0", "\n".join(text_lines))
        self.last_srt_content = "\n".join(srt_blocks)
        self.btn_save_srt.configure(state="normal")

    def format_ms(self, ms):
        total_sec = ms // 1000
        mins = total_sec // 60
        secs = total_sec % 60
        millis = ms % 1000
        return f"{mins:02d}:{secs:02d}.{millis:03d}"

    def format_srt_time(self, ms):
        total_sec = ms // 1000
        hours = total_sec // 3600
        mins = (total_sec % 3600) // 60
        secs = total_sec % 60
        millis = ms % 1000
        return f"{hours:02d}:{mins:02d}:{secs:02d},{millis:03d}"

    def save_srt_file(self):
        if not self.last_srt_content:
            return
        
        save_path = filedialog.asksaveasfilename(
            defaultextension=".srt",
            filetypes=[("SRT Subtitle File", "*.srt")],
            title="Lưu file phụ đề"
        )
        if save_path:
            try:
                with open(save_path, "w", encoding="utf-8") as f:
                    f.write(self.last_srt_content)
                messagebox.showinfo("Thành công", f"Đã lưu file phụ đề tại:\n{save_path}")
            except Exception as e:
                messagebox.showerror("Lỗi", f"Không thể lưu file: {e}")


    # ==================== CONFIG TAB ====================
    def setup_config_tab(self):
        self.config_frame = ctk.CTkFrame(self.tab_config)
        self.config_frame.pack(padx=20, pady=20, fill="both", expand=True)

        self.lbl_config_title = ctk.CTkLabel(self.config_frame, text="Cấu hình Device ID & Session ID (CapCut)", font=ctk.CTkFont(size=16, weight="bold"))
        self.lbl_config_title.pack(anchor="w", padx=20, pady=20)

        # Config fields
        self.entries = {}
        fields = [
            ("device_id", "Device ID"),
            ("iid", "Install ID (iid)"),
            ("tdid", "Target Device ID (tdid)"),
            ("appvr", "App Version (appvr)"),
            ("region", "Region"),
            ("loc", "Location (loc)"),
            ("lan", "Language (lan)"),
        ]

        # Use grid inside a scrollable frame or directly
        self.fields_frame = ctk.CTkFrame(self.config_frame, fg_color="transparent")
        self.fields_frame.pack(padx=20, pady=10, fill="x")

        for idx, (key, label) in enumerate(fields):
            lbl = ctk.CTkLabel(self.fields_frame, text=label + ":")
            lbl.grid(row=idx, column=0, padx=10, pady=8, sticky="w")
            
            entry = ctk.CTkEntry(self.fields_frame, width=400)
            entry.grid(row=idx, column=1, padx=10, pady=8, sticky="w")
            entry.insert(0, self.device.get(key, ""))
            self.entries[key] = entry

        # Load / Save / Randomize buttons
        self.btn_load_config = ctk.CTkButton(self.config_frame, text="Nhập từ file JSON", command=self.load_config_json)
        self.btn_load_config.pack(side="left", padx=(20, 10), pady=20)

        self.btn_save_config = ctk.CTkButton(self.config_frame, text="Lưu cấu hình thiết bị", command=self.save_config_device)
        self.btn_save_config.pack(side="left", padx=10, pady=20)

        self.btn_randomize_config = ctk.CTkButton(self.config_frame, text="Tạo ngẫu nhiên Device ID", command=lambda: self.randomize_device_ids(quiet=False), fg_color="#8B5CF6", hover_color="#7C3AED")
        self.btn_randomize_config.pack(side="left", padx=10, pady=20)

    def load_config_json(self):
        file_path = filedialog.askopenfilename(
            filetypes=[("JSON files", "*.json")]
        )
        if file_path:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    new_device = json.load(f)
                    for key, entry in self.entries.items():
                        if key in new_device:
                            entry.delete(0, "end")
                            entry.insert(0, str(new_device[key]))
                messagebox.showinfo("Thành công", "Đã đọc cấu hình thiết bị thành công!")
            except Exception as e:
                messagebox.showerror("Lỗi", f"Không thể đọc file: {e}")

    def save_config_device(self):
        for key, entry in self.entries.items():
            self.device[key] = entry.get().strip()
        messagebox.showinfo("Thành công", "Cấu hình thiết bị đã được lưu tạm thời cho các tác vụ tiếp theo!")

    def randomize_device_ids(self, quiet=False):
        import random
        new_did = "".join(str(random.randint(0, 9)) for _ in range(19))
        new_iid = "".join(str(random.randint(0, 9)) for _ in range(19))
        self.device["device_id"] = new_did
        self.device["iid"] = new_iid
        self.device["tdid"] = new_did
        
        # If UI elements exist, update them
        if hasattr(self, "entries") and self.entries:
            for key in ["device_id", "iid", "tdid"]:
                if key in self.entries:
                    self.entries[key].delete(0, "end")
                    self.entries[key].insert(0, self.device[key])
        
        if not quiet:
            messagebox.showinfo("Thành công", f"Đã tạo ngẫu nhiên Device ID mới:\n{new_did}")


if __name__ == "__main__":
    app = CapCutGUI()
    app.mainloop()
