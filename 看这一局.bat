@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || goto badFolder

set "DATA=.local\video-640f86f4"
set "REPLAYS=%DATA%\.local\replays"
if not exist "records\640f86f4.json" goto incomplete
if not exist "start.bat" goto incomplete
if not exist "%REPLAYS%\" mkdir "%REPLAYS%"
if not exist "%REPLAYS%\" goto copyFailed
copy /b /y "records\640f86f4.json" "%REPLAYS%\640f86f4232d4063a424e7dd.json" >nul
if errorlevel 1 goto copyFailed

echo 浏览器打开后，点顶部的「复盘剪辑台」，选带 640f8 的两轮实录。
echo 在「事件时间轴」点一条，用「上一条」「下一条」翻看。请保留这个窗口。
call ".\start.bat" --data-dir "%DATA%" --port 0 %*
set "RESULT=%ERRORLEVEL%"
popd
exit /b %RESULT%

:incomplete
echo 缺少本局录像或启动脚本。请把压缩包全部解压后再试。
goto fail

:copyFailed
echo 无法准备录像副本。请确认游戏文件夹可以写入，磁盘还有空间。
:fail
popd
goto pauseFail

:badFolder
echo 进不了游戏文件夹。请先把压缩包全部解压。
:pauseFail
echo 按任意键关闭窗口。
pause >nul
exit /b 1
