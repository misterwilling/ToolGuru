@echo off
rem Compiles the harvester together with its offline checks and runs them.
rem Needs Mastercam 2022 installed (to compile against its DLLs) but not running.
rem A few Windows message boxes flash up and close by themselves: that is the
rem pop-up watcher being tested. Leave them alone.
setlocal
set "MC=C:\Program Files\Mastercam 2022\Mastercam"
set "NET=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319"
set "OUT=%TEMP%\toolguru_harvester_test"
if not exist "%OUT%" mkdir "%OUT%"

"%NET%\csc.exe" /nologo /target:exe /platform:x64 /warn:4 /main:MastercamHarvest.HarvesterTest ^
  /out:"%OUT%\HarvesterTest.exe" ^
  /r:"%MC%\NETHook3_0.dll" ^
  /r:"%MC%\ToolNetApi.dll" ^
  /r:System.Windows.Forms.dll ^
  /r:System.Xml.dll ^
  /r:System.Drawing.dll ^
  /r:"%NET%\WPF\UIAutomationClient.dll" ^
  /r:"%NET%\WPF\UIAutomationTypes.dll" ^
  /r:"%NET%\WPF\WindowsBase.dll" ^
  "%~dp0..\src\Harvester.cs" "%~dp0HarvesterTest.cs"
if errorlevel 1 (
  echo BUILD FAILED
  exit /b 1
)
"%OUT%\HarvesterTest.exe" "%OUT%\work"
