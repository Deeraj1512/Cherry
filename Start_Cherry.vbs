Option Explicit
Dim sh, cherry, pyw
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = "D:\Cherry"
pyw = "C:\Users\pdeer\AppData\Local\Programs\Python\Python312\pythonw.exe"
sh.Run """" & pyw & """ ""D:\Cherry\main.py""", 0, False