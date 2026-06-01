@echo off
echo Stopping MirrorX services...
taskkill /fi "windowtitle eq MirrorX-Backend*" /t /f >nul 2>&1
taskkill /fi "windowtitle eq MirrorX-Frontend*" /t /f >nul 2>&1
echo Done.
