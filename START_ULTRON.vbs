Option Explicit
Dim shell, fs, root, pythonCommand, result
Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
root = fs.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = root

Function Quoted(value)
    Quoted = Chr(34) & value & Chr(34)
End Function

Function TryRun(command)
    On Error Resume Next
    Err.Clear
    TryRun = shell.Run(command, 0, True)
    If Err.Number <> 0 Then TryRun = -1
    On Error GoTo 0
End Function

Function IsPython(command)
    IsPython = (TryRun(command & " -c " & Quoted("import struct,sys;sys.exit(not(sys.version_info[:2]==(3,12) and struct.calcsize('P')==8))")) = 0)
End Function

Function RegisteredPython(key)
    Dim path
    On Error Resume Next
    path = shell.RegRead(key)
    If Err.Number <> 0 Then path = ""
    On Error GoTo 0
    If path <> "" Then
        If fs.FileExists(path) Then
            If IsPython(Quoted(path)) Then
                RegisteredPython = Quoted(path)
                Exit Function
            End If
        End If
    End If
    RegisteredPython = ""
End Function

Function FindPython()
    Dim path, command
    path = root & "\.venv\Scripts\pythonw.exe"
    If fs.FileExists(path) Then
        If IsPython(Quoted(path)) Then
            FindPython = Quoted(path)
            Exit Function
        End If
    End If
    path = shell.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Python312\pythonw.exe"
    If fs.FileExists(path) Then
        If IsPython(Quoted(path)) Then
            FindPython = Quoted(path)
            Exit Function
        End If
    End If
    command = RegisteredPython("HKCU\Software\Python\PythonCore\3.12\InstallPath\WindowedExecutablePath")
    If command = "" Then command = RegisteredPython("HKLM\Software\Python\PythonCore\3.12\InstallPath\WindowedExecutablePath")
    If command = "" Then
        If IsPython("pyw.exe -3.12") Then command = "pyw.exe -3.12"
    End If
    FindPython = command
End Function

pythonCommand = FindPython()
If pythonCommand = "" Then
    result = TryRun("winget.exe install --id Python.Python.3.12 --exact --scope user --silent --accept-package-agreements --accept-source-agreements --disable-interactivity")
    pythonCommand = FindPython()
    If pythonCommand = "" Then
        MsgBox "Python 3.12 x64 could not be installed automatically. Install it using Windows App Installer or python.org, then open ULTRON again.", 16, "ULTRON Setup"
        WScript.Quit 1
    End If
End If
shell.Run pythonCommand & " -m scripts.bootstrap_windows", 0, False
