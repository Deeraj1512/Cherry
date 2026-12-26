' Start_Cherry.vbs - launches Cherry hidden at logon (pythonw, no console window).
' Put a shortcut to this file in shell:startup (Win+R -> shell:startup).
'
' Proper Option Explicit + declared variables (sh = WScript.Shell, cherry =
' path to main.py, pyw = full path to pythonw.exe) so the Startup environment
' PATH can never break the launch.
Option Explicit
Dim sh, cherry, pyw
Set sh = CreateObject("WScript.Shell")
cherry = "D:\Cherry\main.py"
pyw = "C:\Users\pdeer\AppData\Local\Programs\Python\Python312\pythonw.exe"

sh.CurrentDirectory = "D:\Cherry"
sh.Run """" & pyw & """ """ & cherry & """", 0, False
