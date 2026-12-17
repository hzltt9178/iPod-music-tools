@echo off
setlocal
set "LOCAL_PY=%~dp0.python\python.exe"
if exist "%LOCAL_PY%" (
    "%LOCAL_PY%" %*
    exit /b %ERRORLEVEL%
)
if defined IPOD_FALLBACK_PYTHON if exist "%IPOD_FALLBACK_PYTHON%" (
    "%IPOD_FALLBACK_PYTHON%" %*
    exit /b %ERRORLEVEL%
)
python %*
exit /b %ERRORLEVEL%
