' Start the remote-control host with no visible window.
' A copy in the Windows Startup folder runs this at login (see README).
Option Explicit
Dim fso, sh, root, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
cmd = root & "\scripts\start_host.cmd"
sh.Run Chr(34) & cmd & Chr(34), 0, False
