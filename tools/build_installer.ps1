# PigHoush Cut · 安装器构建（Inno Setup 6 / ISCC）
#
# 用法（PowerShell 7）：
#   pwsh -NoProfile -File tools\build_installer.ps1                  # 复用已有冻结包目录
#   pwsh -NoProfile -File tools\build_installer.ps1 -RebuildApp      # 先重跑 build_frozen -NoZip
#   pwsh -NoProfile -File tools\build_installer.ps1 -NoModels        # 不内置核心模型（安装器小很多）
#
# 产物：runtime\build_installer\out\PigHoushCut-<版本>-win64-setup.exe (+ .sha256)
#
# 分工：build_frozen.ps1 出「目录 + zip」，这里只把目录 + 模型装进一个 exe。
# 模型分两档，安装器只内置 core（人脸 / 人声 / 字幕 small）；medium（1348 MB）体积过大，
# 不做内置，装完在 runtime\models\README.txt 里指向单独的模型包。

param(
    [string]$Root = "D:\PigHoush Tools\PigHoush Cut",
    [string]$Version = "",
    [string]$Iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    [switch]$RebuildApp,
    [switch]$NoModels
)
$ErrorActionPreference = "Stop"
$py = Join-Path $Root "runtime\editor-python\Scripts\python.exe"
$buildFrozen = Join-Path $Root "runtime\build_frozen"
$distApp = Join-Path $buildFrozen "dist\PigHoushCut"
$bi = Join-Path $Root "runtime\build_installer"
$stage = Join-Path $bi "stage"
$stageApp = Join-Path $stage "app"
$stageModels = Join-Path $stage "models"
$out = Join-Path $bi "out"

if (-not (Test-Path $py)) { throw "找不到解释器 $py" }
if (-not (Test-Path $Iscc)) { throw "找不到 ISCC：$Iscc（winget install JRSoftware.InnoSetup）" }

if (-not $Version) {
    $Version = (& $py -c "import sys; sys.path.insert(0,r'$Root'); from app.engine.compositor import ENGINE_TAG; print(ENGINE_TAG.lstrip('v'))").Trim()
}
Write-Host "版本 $Version"

# ---- 1. 冻结目录：没有就（或要求）重建
if ($RebuildApp -or -not (Test-Path (Join-Path $distApp "PigHoushCut.exe"))) {
    Write-Host "重建冻结目录（build_frozen -NoZip）…"
    & pwsh -NoProfile -File (Join-Path $Root "tools\build_frozen.ps1") -Root $Root -Version $Version -NoZip
    if ($LASTEXITCODE -ne 0) { throw "build_frozen 失败" }
}
if (-not (Test-Path (Join-Path $distApp "PigHoushCut.exe"))) { throw "冻结目录里没有 PigHoushCut.exe" }

# ---- 2. 舞台：清场后 robocopy 过去的（/MIR 只清目标，不动源）
New-Item -ItemType Directory -Force -Path $bi, $out | Out-Null
foreach ($p in @($stage, $stageApp, $stageModels)) {
    if (Test-Path $p) { Remove-Item -LiteralPath $p -Recurse -Force }
}
New-Item -ItemType Directory -Force -Path $stageApp | Out-Null
Write-Host "拷贝应用文件…"
& robocopy $distApp $stageApp /MIR /NFL /NDL /NJH /NJS /MT:16 | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy 应用目录失败（$LASTEXITCODE）" }

# ---- 3. 核心模型（可选内置）
if (-not $NoModels) {
    $coreZip = Get-ChildItem $buildFrozen -Filter "PigHoushCut-models-core-*.zip" |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $coreZip) { throw "没找到 PigHoushCut-models-core-*.zip（先跑 tools\build_models.ps1）" }
    Write-Host ("解 core 模型包 {0}（{1:N1} MB）…" -f $coreZip.Name, ($coreZip.Length / 1MB))
    New-Item -ItemType Directory -Force -Path $stageModels | Out-Null
    # 模型包根就是 runtime\models\*，解到 stage\models 后原样落 {app}\runtime\models
    & tar -x -f $coreZip.FullName -C $stageModels
    if ($LASTEXITCODE -ne 0) { throw "解压模型包失败" }
    # 模型包里可能带着自己的说明；安装器会重写一份，先清掉避免两份
    Get-ChildItem $stageModels -Filter "模型说明.txt" -Recurse | Remove-Item -Force -ErrorAction SilentlyContinue
}

# ---- 4. 图标：从品牌图现做（仓库不存 .ico）
$ico = Join-Path $bi "pigcut.ico"
& $py -c @"
from PIL import Image
Image.open(r'$Root\assets\logo-white.png').convert('RGBA').save(r'$ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
print('ico ok')
"@
if ($LASTEXITCODE -ne 0) { throw "生成图标失败" }

# ---- 5. 写 .iss
$iss = Join-Path $bi "pigcut.iss"
$modelsNote = @"
PigHoush Cut · AI 模型目录（由安装器写入）

已随安装器装入（核心）：
  runtime\models\face\face_detection_yunet_2023mar.onnx     人脸检测：美颜追脸 / 美体 / 多机位宫格
  runtime\models\vocals\Kim_Vocal_2.onnx                    人声分离：人声 / 伴奏分轨
  runtime\models\whisper\small\                             字幕识别（small，够日常口播）
另外 face\ 下还有几个 haar 级联，给老路径兜底。

未随安装器分发（可选）：
  runtime\models\whisper\medium\                            字幕 medium，精度更高但 1348 MB
  需要时下载 PigHoushCut-models-medium-*.zip（GitHub Release），解压后把 whisper\medium 放进来即可。

缺模型时程序照常剪辑 / 导出，只有右栏 AI 页对应卡片报缺，不会闪退。
"@
$modelsNote.Replace("`r`n", "`n").Replace("`n", "`r`n") |
    Set-Content -Path (Join-Path $bi "models-readme.txt") -Encoding utf8 -NoNewline
# 模型走「任务」而不是「组件」：一个安装器里只有一个可勾选项，多一层组件页反而绕。
# 任务**不加** checkedonce：那个标记在 /VERYSILENT 静默安装下不会自动勾选，实测装完只有 models\README.txt、
# 模型一个都没落盘（自检报「缺 1 项 AI 模型包」）。不带 Flags 的任务在交互与静默安装里都默认勾选。
# Inno 的 Files 条目可以挂 Tasks，没勾就不拷。
# DestDir 必须是 {app}：模型包根已经是 runtime\models\*，落到 {app} 才正好对上
# （写成 {app}\runtime\models 会多套一层，实测装完在 models\runtime\models 里）。
$modelsLine = if (-not $NoModels) {
    'Source: "stage\models\*"; DestDir: "{app}"; Tasks: models; Flags: ignoreversion recursesubdirs createallsubdirs' +
    "`r`n" + 'Source: "models-readme.txt"; DestDir: "{app}\runtime\models"; DestName: "README.txt"; Tasks: models; Flags: ignoreversion'
} else { "" }
$modelsTask = if (-not $NoModels) {
    'Name: "models"; Description: "核心 AI 模型（人脸检测 / 人声分离 / 字幕 small，约 486 MB）"; GroupDescription: "附加组件："'
} else { "" }

$issText = @"
; PigHoush Cut 安装器 —— 由 tools\build_installer.ps1 生成，勿手改
[Setup]
AppId={{9F3A6C21-5D47-4B8E-9C1A-7E2B4F6D8A03}
AppName=PigHoush Cut
AppVersion=$Version
AppVerName=PigHoush Cut $Version
AppPublisher=PigHoush Studio
AppPublisherURL=https://github.com/PigHoush/PigHoush-Cut
AppSupportURL=https://github.com/PigHoush/PigHoush-Cut/issues
AppUpdatesURL=https://github.com/PigHoush/PigHoush-Cut/releases
DefaultDirName={autopf}\PigHoush Cut
DefaultGroupName=PigHoush Cut
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=out
OutputBaseFilename=PigHoushCut-$Version-win64-setup
SetupIconFile=pigcut.ico
UninstallDisplayIcon={app}\PigHoushCut.exe
UninstallDisplayName=PigHoush Cut $Version
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
LicenseFile=stage\app\LICENSE.txt
CloseApplications=yes
CloseApplicationsFilter=*.exe

[Languages]
Name: "zh"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："; Flags: unchecked
$modelsTask

[Files]
Source: "stage\app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
$modelsLine

[Icons]
Name: "{autoprograms}\PigHoush Cut"; Filename: "{app}\PigHoushCut.exe"
Name: "{autodesktop}\PigHoush Cut"; Filename: "{app}\PigHoushCut.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PigHoushCut.exe"; Description: "立即启动 PigHoush Cut"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\runtime\cache"

[Code]
// 装完检查 exe 是否在（装错盘 / 杀软拦的情况给出人话提示）
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (not FileExists(ExpandConstant('{app}\PigHoushCut.exe'))) then
    MsgBox('PigHoushCut.exe 没有落到安装目录，可能被杀毒软件拦截。请把它加入白名单后重装。', mbError, MB_OK);
end;
"@

$issText = $issText.Replace("`r`n", "`n").Replace("`n", "`r`n")
[IO.File]::WriteAllText($iss, $issText, (New-Object Text.UTF8Encoding($false)))

# ---- 6. 编译
Write-Host "ISCC 编译…（900 MB 级，慢，10~20 分钟）"
$sw = [Diagnostics.Stopwatch]::StartNew()
& $Iscc $iss
if ($LASTEXITCODE -ne 0) { throw "ISCC 失败（exit=$LASTEXITCODE）" }
$sw.Stop()

$setupExe = Join-Path $out ("PigHoushCut-{0}-win64-setup.exe" -f $Version)
if (-not (Test-Path $setupExe)) { throw "没出 setup.exe" }
$sha = (Get-FileHash $setupExe -Algorithm SHA256).Hash.ToLower()
[IO.File]::WriteAllText($setupExe + ".sha256", "$sha  $([IO.Path]::GetFileName($setupExe))", (New-Object Text.UTF8Encoding($false)))
Write-Host ("setup: {0}  {1:N1} MB  {2:N1}s" -f $setupExe, ((Get-Item $setupExe).Length / 1MB), $sw.Elapsed.TotalSeconds)
Write-Host "sha256: $sha"
