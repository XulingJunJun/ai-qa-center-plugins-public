@echo off
setlocal
pushd "%~dp0" || exit /b 1
".\plugins\ai-qa-center\python\python.exe" -IBS -X utf8 ".\install.py"
set "qa_result=%errorlevel%"
popd
pause
exit /b %qa_result%
