@echo off
chcp 65001 >nul
cd /d "%~dp0"
title MiniLauncher Discord Support Bot
if not exist ".env" (
  echo Не найден файл .env рядом с bot.py
  echo Скопируйте .env.example в .env и заполните DISCORD_BOT_TOKEN и DISCORD_ADMIN_USER_ID.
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
