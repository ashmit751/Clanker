' Clanker — Silent Background Launcher
' Launches Clanker in the background without keeping a command prompt window open.

Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
strDir = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = strDir

' Run start.bat hidden (window style 0)
WshShell.Run "cmd /c """ & strDir & "\start.bat""", 0, False
Set WshShell = Nothing
Set fso = Nothing
