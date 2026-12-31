; 九嗶（JOBI）安裝程式：產出單一檔案 dist\JOBI_local.exe。用 Inno Setup 6 編譯：ISCC.exe installer\JOBI_local.iss
; 不包模型（第一次啟動時由程式自己從網路下載），也不包 data\（使用者資料）。
; 安裝位置、捷徑、「應用程式」清單的登記都要跟 app\installinfo.py 一致，移除由 LocalChat.exe --uninstall 處理。

#define Ver "0.1.0"
#define Src ".."
#define UninstKey "Software\Microsoft\Windows\CurrentVersion\Uninstall\LocalChat"

[Setup]
AppId=LocalChat
AppName=九嗶
AppVersion={#Ver}
AppVerName=九嗶 {#Ver}
AppPublisher=九嗶
VersionInfoVersion={#Ver}
VersionInfoDescription=九嗶（JOBI）安裝程式
OutputDir={#Src}\dist
OutputBaseFilename=JOBI_local
DefaultDirName={code:InstallDir}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
Uninstallable=no
DisableWelcomePage=yes
DisableDirPage=no
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
DirExistsWarning=no
; 模型約 2.4 GB，加上解壓縮時的暫存
ExtraDiskSpaceRequired=2800000000
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4

[Files]
Source: "{#Src}\LocalChat.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Src}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Src}\engine\*"; DestDir: "{app}\engine"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Src}\web\*"; DestDir: "{app}\web"; Excludes: "__pycache__"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Src}\skills\*"; DestDir: "{app}\skills"; Excludes: "__pycache__"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Src}\certs\*"; DestDir: "{app}\certs"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Src}\README.md"; DestDir: "{app}"; Flags: ignoreversion
; 放在 _internal 裡，移除程式才會一起刪掉
Source: "{#Src}\LICENSE"; DestDir: "{app}\_internal"; DestName: "LICENSE-JOBI.txt"; Flags: ignoreversion

[Icons]
Name: "{userdesktop}\九嗶"; Filename: "{app}\LocalChat.exe"; WorkingDir: "{app}"
Name: "{userprograms}\九嗶"; Filename: "{app}\LocalChat.exe"; WorkingDir: "{app}"

[Registry]
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: string; ValueName: "DisplayName"; ValueData: "九嗶"
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: string; ValueName: "DisplayVersion"; ValueData: "{#Ver}"
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: string; ValueName: "Publisher"; ValueData: "九嗶"
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: string; ValueName: "InstallLocation"; ValueData: "{app}"
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: string; ValueName: "DisplayIcon"; ValueData: "{app}\LocalChat.exe,0"
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: string; ValueName: "UninstallString"; ValueData: """{app}\LocalChat.exe"" --uninstall"
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: dword; ValueName: "NoModify"; ValueData: "1"
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: dword; ValueName: "NoRepair"; ValueData: "1"
Root: HKCU; Subkey: "{#UninstKey}"; ValueType: dword; ValueName: "EstimatedSize"; ValueData: "354000"

[Run]
Filename: "{app}\LocalChat.exe"; WorkingDir: "{app}"; Flags: nowait skipifsilent

[LangOptions]
LanguageName=繁體中文
LanguageID=$0404
DialogFontName=Microsoft JhengHei UI

[Messages]
SetupAppTitle=安裝九嗶
SetupWindowTitle=安裝 %1
ButtonBack=< 上一步
ButtonNext=下一步 >
ButtonInstall=安裝
ButtonOK=確定
ButtonCancel=取消
ButtonYes=是
ButtonNo=否
ButtonFinish=完成
ButtonBrowse=瀏覽…
ButtonWizardBrowse=變更…
ButtonNewFolder=建立新資料夾
ClickNext=
BeveledLabel=
BrowseDialogTitle=選擇資料夾
BrowseDialogLabel=選擇要安裝的資料夾，然後按「確定」。
NewFolderName=新資料夾
WizardSelectDir=安裝九嗶
SelectDirDesc=按「安裝」就會開始，完成後自動啟動。
SelectDirLabel3=[name] 會安裝到這個資料夾：
SelectDirBrowseLabel=第一次啟動時會從網路下載 AI 模型（約 2.4 GB），請保持連線。
DiskSpaceGBLabel=連同模型至少需要 [gb] GB 的可用空間。
DiskSpaceMBLabel=連同模型至少需要 [mb] MB 的可用空間。
InvalidPath=請輸入包含磁碟機代號的完整路徑，例如：%n%nC:\九嗶
InvalidDrive=這個磁碟機不存在或無法存取，請選擇其他位置。
InvalidDirName=資料夾名稱無效。
BadDirName32=資料夾名稱不能包含下列字元：%n%n%1
DirNameTooLong=資料夾名稱或路徑太長。
DiskSpaceWarningTitle=磁碟空間不足
DiskSpaceWarning=連同模型至少需要 %1 KB 的可用空間，但這個磁碟機只剩 %2 KB。%n%n仍要繼續嗎？
WizardPreparing=準備安裝
PreparingDesc=正在準備安裝 [name]。
ApplicationsFound=下列程式正在使用需要更新的檔案，建議讓安裝程式自動關閉它們。
ApplicationsFound2=下列程式正在使用需要更新的檔案，建議讓安裝程式自動關閉它們，安裝完成後會再重新啟動。
CloseApplications=自動關閉這些程式（&A）
DontCloseApplications=不要關閉（&D）
ErrorCloseApplications=無法自動關閉所有程式，請先自行關閉九嗶再繼續。
CannotContinue=安裝無法繼續，請按「取消」離開。
WizardInstalling=正在安裝
InstallingLabel=正在安裝 [name]，請稍候。
StatusClosingApplications=正在關閉程式…
StatusCreateDirs=正在建立資料夾…
StatusExtractFiles=正在解壓縮檔案…
StatusCreateIcons=正在建立捷徑…
StatusCreateRegistryEntries=正在登記到 Windows 的應用程式清單…
StatusRunProgram=正在啟動九嗶…
StatusRestartingApplications=正在重新啟動程式…
StatusRollback=正在還原…
ExitSetupTitle=離開安裝
ExitSetupMessage=安裝還沒完成，現在離開就不會安裝九嗶。%n%n要離開嗎？
ErrorTitle=錯誤
SetupAborted=安裝沒有完成。%n%n請排除問題後再執行一次。
ErrorCreatingDir=無法建立資料夾「%1」
ErrorReplacingExistingFile=取代現有檔案時發生錯誤：
ErrorExecutingProgram=無法執行：%n%1
SetupFileCorrupt=安裝檔已損毀，請重新下載。
SetupFileCorruptOrWrongVer=安裝檔已損毀，請重新下載。
SourceIsCorrupted=安裝檔已損毀，請重新下載。
WinVersionTooLowError=需要 %1 %2 以上的版本。
OnlyOnTheseArchitectures=九嗶只能安裝在 64 位元（x64）的 Windows。
AbortRetryIgnoreSelectAction=請選擇
AbortRetryIgnoreRetry=重試（&T）
AbortRetryIgnoreIgnore=略過這個錯誤並繼續（&I）
AbortRetryIgnoreCancel=取消安裝
FileAbortRetryIgnoreSkipNotRecommended=略過這個檔案（&S，不建議）
FileAbortRetryIgnoreIgnoreNotRecommended=略過這個錯誤並繼續（&I，不建議）

[Code]
{ 更新時沿用上次的安裝位置（跟 installinfo.registered_dir 讀同一個值） }
function InstallDir(Param: String): String;
begin
  if not RegQueryStringValue(HKCU, '{#UninstKey}', 'InstallLocation', Result) or (Result = '') then
    Result := ExpandConstant('{localappdata}\Programs\LocalChat');
end;

{ 只有這一頁，按下去就開始安裝，所以按鈕寫「安裝」而不是「下一步」 }
procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpSelectDir then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
end;
