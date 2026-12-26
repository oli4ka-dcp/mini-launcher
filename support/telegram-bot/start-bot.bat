@echo off
chcp 65001 >nul
cd /d "%~dp0"
title MiniLauncher Support Bot
if not exist ".env" (
  echo Не найден файл .env рядом с bot.py
  echo Скопируйте .env.example в .env и заполните токен и chat_id администратора.
  pause
  exit /b 1
)
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 bot.py
) else (
  python bot.py
)
pause
