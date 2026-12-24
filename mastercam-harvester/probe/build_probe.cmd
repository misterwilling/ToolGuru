@echo off
rem Builds MastercamHarvestProbe4.dll with the C# compiler that ships with Windows.
rem Nothing needs installing. Mastercam must be CLOSED (it locks the DLL while loaded).
setlocal
set "MC=C:\Program Files\Mastercam 2022\Mastercam"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

"%CSC%" /nologo /target:library /platform:x64 /optimize+ /warn:4 ^
  /out:"%~dp0MastercamHarvestProbe4.dll" ^
  /r:"%MC%\NETHook3_0.dll" ^
  /r:"%MC%\ToolNetApi.dll" ^
  "%~dp0HarvestProbe.cs"
if errorlevel 1 (
  echo BUILD FAILED
  exit /b 1
)
echo Built "%~dp0MastercamHarvestProbe4.dll"
