@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || goto badFolder
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "CHECK=import sys; sys.exit(sys.version_info[:2] != (3, 13))"
set "RESULT=2"
if not exist "verify.py" goto incomplete
if not exist "records\640f86f4.json" goto incomplete

set "PY=.venv\Scripts\python.exe"
%PY% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto verify
set "PY=py -3.13"
%PY% -c "%CHECK%" >nul 2>&1
if not errorlevel 1 goto verify
set "PY=python"
%PY% -c "%CHECK%" >nul 2>&1
if errorlevel 1 goto needPython

:verify
echo 正在核对视频这一局的开局承诺、投票和胜负。
%PY% verify.py "records\640f86f4.json" --expected cc8f6bba6fc113ebac9a9f6a577c5478241e147ea1520b47664bdf4b091323a2
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="1" goto mismatch
if not "%RESULT%"=="0" goto unreadable
echo 核对通过。开局承诺对得上，按录像重算的投票和胜负也一致。
echo 这不能证明每句台词都没改过。请再对照视频开场的 64 位承诺。
goto done

:mismatch
echo 核对没通过。开局承诺或对局记录有不一致，请看上面的原因。
goto done

:unreadable
echo 没能完成核对。请检查录像文件是否完整，或重新解压后再试。
goto done

:needPython
echo 没能核对。没找到 Python 3.13，可能还没安装，或版本不对。
echo 请到 https://www.python.org/downloads/windows/ 下载 Python 3.13.x 的 Windows 安装包。
echo 安装时勾选 Add python.exe to PATH，再点 Install Now。装好后重新双击。
goto done

:incomplete
echo 没能核对。找不到验算程序或本局录像，请把压缩包全部解压后再试。
:done
popd
goto finish

:badFolder
set "RESULT=2"
echo 没能核对。请把压缩包全部解压到可打开的文件夹。
:finish
echo 按任意键关闭窗口。
pause >nul
exit /b %RESULT%
