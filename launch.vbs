Option Explicit

Dim shell, fs, root, executable, command
Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
root = fs.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = root

executable = FindExecutable("pyw.exe")
If executable <> "" Then
    command = Quote(executable) & " -3 " & Quote(fs.BuildPath(root, "routeflip.py"))
Else
    executable = FindExecutable("pythonw.exe")
    If executable <> "" Then
        command = Quote(executable) & " " & Quote(fs.BuildPath(root, "routeflip.py"))
    Else
        ' Keep errors visible if only a console Python installation is available.
        shell.Run Quote(fs.BuildPath(root, "launch.cmd")), 1, False
        WScript.Quit
    End If
End If

shell.Run command, 0, False

Function FindExecutable(name)
    Dim process, output
    Set process = shell.Exec("where.exe " & name)
    output = process.StdOut.ReadAll
    If process.ExitCode = 0 And Len(Trim(output)) > 0 Then
        FindExecutable = Split(Replace(output, vbCr, ""), vbLf)(0)
    Else
        FindExecutable = ""
    End If
End Function

Function Quote(value)
    Quote = Chr(34) & value & Chr(34)
End Function
