# PigHoush Cut · 模型分包（core / medium 两个 zip，供免安装包补齐 AI 能力）
#
# 用法（PowerShell 7）：
#   pwsh -NoProfile -File tools\build_models.ps1
#   pwsh -NoProfile -File tools\build_models.ps1 -Version 0.8.1 -OutDir runtime\build_frozen
#
# 为什么分包：
#   core   = face(YuNet+haar) + vocals(Kim_Vocal_2) + whisper/small  —— 约 0.5 GB，AI 四项里三项靠它
#   medium = whisper/medium                                          —— 约 1.46 GB，只有长片字幕精度要求高才需要
# 包里根目录就是 runtime\models\...，用户把 zip 解压到 PigHoushCut.exe 所在目录即到位，不用手搬。

param(
    [string]$Root = "D:\PigHoush Tools\PigHoush Cut",
    [string]$Version = "0.8.1",
    [string]$OutDir = "",
    [switch]$NoZip
)
$ErrorActionPreference = "Stop"
$models = Join-Path $Root "runtime\models"
if (-not $OutDir) { $OutDir = Join-Path $Root "runtime\build_frozen" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

# faster-whisper 在模型目录里会留 .cache\huggingface 的下载元数据，纯垃圾，不打进包（下面用 -notlike '*\.cache\*' 排除）

function Stage {
    param([string]$Name, [string[]]$Paths, [string]$Desc)
    $stage = Join-Path $Root "runtime\build_frozen\_models_stage\$Name"
    if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    foreach ($rel in $Paths) {
        $src = Join-Path $models $rel
        if (-not (Test-Path $src)) { throw "缺模型：$src" }
        $dst = Join-Path $stage ("runtime\models\" + $rel)
        New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
        if ((Get-Item $src).PSIsContainer) {
            Get-ChildItem $src -Recurse -File | Where-Object { $_.FullName -notlike '*\.cache\*' } | ForEach-Object {
                $sub = $_.FullName.Substring($src.Length).TrimStart('\')
                $to = Join-Path $dst $sub
                New-Item -ItemType Directory -Force -Path (Split-Path $to) | Out-Null
                Copy-Item $_.FullName $to
            }
        } else {
            Copy-Item $src $dst
        }
    }
    $txt = @"
PigHoush Cut 模型包 · $Name · v$Version

用法：把本压缩包解压到 PigHoushCut.exe 所在的文件夹（覆盖/新建都行），
解压后目录应为：<安装目录>\runtime\models\...

内容：$Desc

想核对是否到位，双击目录里的 PigHoushCut.exe 带 --selftest 跑一遍，看「AI 模型包」一行。
模型来源与许可见仓库 THIRD-PARTY.md。
"@
    $txt | Set-Content -Encoding utf8 (Join-Path $stage "模型说明.txt")
    return $stage
}

$sets = @(
    @{ Name = "core";   Paths = @("face", "vocals", "whisper\small");       Desc = "人脸检测(YuNet+haar) / 人声分离(Kim_Vocal_2) / 字幕 small" },
    @{ Name = "medium"; Paths = @("whisper\medium");                        Desc = "字幕 medium（长片精度更高，慢 2-3 倍）" }
)

foreach ($s in $sets) {
    $stage = Stage -Name $s.Name -Paths $s.Paths -Desc $s.Desc
    $size = (Get-ChildItem $stage -Recurse -File | Measure-Object Length -Sum).Sum
    "  $($s.Name)：目录 {0:N1} MB" -f ($size / 1MB)
    if ($NoZip) { continue }
    $zip = Join-Path $OutDir ("PigHoushCut-models-" + $s.Name + "-" + $Version + ".zip")
    if (Test-Path $zip) { Remove-Item $zip -Force }
    # 相对路径打包：压缩包根就是 runtime\models\...，解压到安装目录即到位
    Push-Location $stage
    try { tar -a -c -f $zip . } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "打 zip 失败：$zip" }
    $mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
    "  zip：$zip（$mb MB）"
    $sha = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
    "  SHA256 $sha"
    "$sha  $(Split-Path $zip -Leaf)" | Add-Content -Encoding utf8 (Join-Path $OutDir "PigHoushCut-models-$($s.Name)-$Version.sha256")
}

"完成。模型包根目录 = runtime\models\，解压到 PigHoushCut.exe 同级即可。"
