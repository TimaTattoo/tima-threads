@echo off
rem Шукає Python 3.11-3.13 (Playwright під них точно працює), інакше бере будь-який
set PY=
for %%V in (3.13 3.12 3.11) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>nul && set PY=py -%%V
  )
)
if not defined PY (
  where py >nul 2>nul && (set PY=py -3) || (set PY=python)
)
