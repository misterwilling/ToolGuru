@echo off
rem Builds the ToolGuru Mastercam harvester with the C# compiler that ships with Windows.
rem Nothing needs installing.
rem
rem Mastercam keeps a loaded add-in locked and cached until it closes, so every
rem build gets a NEW file name: raise BUILD below each time the source changes.
setlocal
set "BUILD=5"
set "MC=C:\Program Files\Mastercam 2022\Mastercam"
set "NET=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319"
set "CSC=%NET%\csc.exe"
set "OUT=%~dp0ToolGuruMastercamHarvester%BUILD%.dll"

rem The UIAutomation libraries are part of Windows' .NET Framework; the pop-up
rem watcher uses them to read the wording of boxes Mastercam draws itself.
"%CSC%" /nologo /target:library /platform:x64 /optimize+ /warn:4 ^
  /out:"%OUT%" ^
  /r:"%MC%\NETHook3_0.dll" ^
  /r:"%MC%\ToolNetApi.dll" ^
  /r:System.Windows.Forms.dll ^
  /r:System.Xml.dll ^
  /r:"%NET%\WPF\UIAutomationClient.dll" ^
  /r:"%NET%\WPF\UIAutomationTypes.dll" ^
  /r:"%NET%\WPF\WindowsBase.dll" ^
  "%~dp0src\Harvester.cs"
if errorlevel 1 (
  echo BUILD FAILED
  exit /b 1
)
echo Built "%OUT%"
