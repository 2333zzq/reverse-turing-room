@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || goto badFolder
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "VENV_PY=.venv\Scripts\python.exe"
set "CHECK=import sys; sys.exit(sys.version_info[:2] != (3, 13))"

if not exist "run.py" goto incomplete
if not exist "requirements.txt" goto incomplete
if exist "%VENV_PY%" goto checkEnv

set "BASE=py -3.13"
%BASE% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto createEnv
set "BASE=python"
%BASE% -c "%CHECK%" >nul 2>&1
if errorlevel 1 goto needPython

:createEnv
echo 首次启动，正在创建游戏专用的 Python 环境，请稍等。
%BASE% -m venv ".venv"
if errorlevel 1 goto envFailed

:checkEnv
"%VENV_PY%" -c "%CHECK%" >nul 2>&1
if errorlevel 1 goto badEnv
"%VENV_PY%" -c "import fastapi, uvicorn, pydantic, mcp, httpx, cryptography, websockets, win32job" >nul 2>&1
if not errorlevel 1 goto run

echo 正在联网下载并安装游戏依赖，请保持窗口打开。
"%VENV_PY%" -m pip --require-virtualenv --disable-pip-version-check install -r "requirements.txt"
if errorlevel 1 goto installFailed

:run
"%VENV_PY%" run.py %*
if errorlevel 1 goto runFailed
popd
exit /b 0

:badEnv
echo 文件夹里的 .venv 已失效，或用的不是 Python 3.13。
echo 请关闭游戏，把 .venv 文件夹改名为 .venv-old，再重新启动。
goto pythonHelp

:needPython
echo 没找到可用的 Python 3.13，可能还没安装，或版本不对。
:pythonHelp
echo 请到 https://www.python.org/downloads/windows/ 下载 Python 3.13.x 的 Windows 安装包。
echo 安装时勾选 Add python.exe to PATH，再点 Install Now。
echo 安装完成后关闭这个窗口，重新双击刚才的脚本。
goto fail

:incomplete
echo 找不到游戏文件。请先把压缩包全部解压，再双击启动。
goto fail

:envFailed
echo 创建环境失败。请确认已全部解压，文件夹可以写入，并已完整安装 Python 3.13。
goto fail

:installFailed
echo 游戏依赖没有装好。请检查网络连接和上面的提示，再双击重试。
goto fail

:runFailed
echo 启动失败，请看上面的提示。如果端口已占用，请先关掉之前的启动窗口。
:fail
popd
goto pauseFail

:badFolder
echo 进不了游戏文件夹。请把压缩包全部解压到可写的文件夹。
:pauseFail
echo 按任意键关闭窗口。
pause >nul
exit /b 1
