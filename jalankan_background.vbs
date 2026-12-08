' Menjalankan bot keuangan di background (tanpa jendela).
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = folder
py = folder & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then
  MsgBox "Library belum terpasang. Jalankan run.bat sekali dulu, lalu coba lagi.", 48, "Finance Bot"
  WScript.Quit 1
End If
If Not fso.FileExists(folder & "\.env") Then
  MsgBox "File .env belum ada. Jalankan run.bat sekali dulu dan isi token bot.", 48, "Finance Bot"
  WScript.Quit 1
End If
sh.Run """" & py & """ -m bot.main", 0, False
