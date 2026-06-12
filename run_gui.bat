@echo off
title CapCut TTS & STT GUI
echo Dang khoi dong CapCut GUI...
python gui.py
if %errorlevel% neq 0 (
    echo.
    echo Co loi xay ra khi chay GUI. Vui long kiem tra xem da cai dat customtkinter va requests chua:
    echo pip install customtkinter requests
    echo.
    pause
)
