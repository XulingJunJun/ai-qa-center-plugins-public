@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
".\python\python.exe" -IBS -X utf8 ".\desktop_setup.py"
set "qa_result=%errorlevel%"
popd
pause
exit /b %qa_result%
