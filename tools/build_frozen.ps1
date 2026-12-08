# PigHoush Cut · 免安装包构建（PyInstaller onedir + 手工补资源 + 自检 + 打包 zip）
#
# 用法（PowerShell 7）：
#   pwsh -NoProfile -File tools\build_frozen.ps1
#   pwsh -NoProfile -File tools\build_frozen.ps1 -NoFFmpeg      # 不带 FFmpeg（体积小，首启会提示缺）
#   pwsh -NoProfile -File tools\build_frozen.ps1 -NoZip         # 只出目录，自己看
#
# 为什么不用 --add-data 塞 runtime：打包后 app 用 app\roots.py 把“根”定在 exe 同级，
# PyInstaller 的 --add-data 会落到 _internal 里，路径对不上；资源一律构建完手工拷贝到 exe 旁边。

param(
    [string]$Root = "D:\PigHoush Tools\PigHoush Cut",
    [string]$Version = "",
    [string]$FFmpegDir = "C:\Users\Lemonkalily\Tools\ffmpeg-9.0.2\bin",
    [switch]$NoFFmpeg,
    [switch]$NoZip
)
$ErrorActionPreference = "Stop"
$py = Join-Path $Root "runtime\editor-python\Scripts\python.exe"
$build = Join-Path $Root "runtime\build_frozen"
$dist = Join-Path $build "dist"
$appDir = Join-Path $dist "PigHoushCut"

if (-not (Test-Path $py)) { throw "找不到解释器 $py" }

# ---- 版本号：默认读 ENGINE_TAG，保证包名与界面一致
if (-not $Version) {
    $Version = (& $py -c "import sys; sys.path.insert(0,r'$Root'); from app.engine.compositor import ENGINE_TAG; print(ENGINE_TAG.lstrip('v'))").Trim()
}
Write-Host "版本 $Version"

# ---- 0. 依赖：PyInstaller（只装进开发解释器，不进包）
& $py -c "import PyInstaller" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "安装 PyInstaller…"
    & $py -m pip install --quiet "pyinstaller==6.16.0"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 安装失败" }
}

# ---- 1. 清场（只清本次会写的目标，别把同目录的模型分包 / 解压验收副本一起删）
# v0.8.1 踩过：原来这里整目录 Remove-Item，重出主包时把 PigHoushCut-models-*.zip 和 _extract_test_* 全带走了。
New-Item -ItemType Directory -Force -Path $build | Out-Null
foreach ($sub in @("dist", "work")) {
    $p = Join-Path $build $sub
    if (Test-Path $p) { Remove-Item -LiteralPath $p -Recurse -Force }
}
foreach ($f in @("PigHoushCut.spec", "pigcut.ico", "selftest.txt")) {
    $p = Join-Path $build $f
    if (Test-Path $p) { Remove-Item -LiteralPath $p -Force }
}

# ---- 2. 图标：png → 多尺寸 ico（仓库里没有 .ico）
$ico = Join-Path $build "pigcut.ico"
& $py -c @"
from PIL import Image
src = r'$Root\assets\logo-white.png'
im = Image.open(src).convert('RGBA')
bg = Image.new('RGBA', im.size, (255, 255, 255, 0))
im.save(r'$ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
print('ico ok')
"@

# ---- 3. PyInstaller
# 说明：app 内部的 mpv / onnxruntime / faster_whisper 都是函数内延迟 import，必须显式 hidden-import，
# 否则包能开但一按“预览/字幕”就 ImportError。rembg 没被任何代码 import（requirements 里的历史项），
# 交给 --exclude-module 直接剔掉，省 100MB+ 与 torch 网络。
$pyiArgs = @(
    "--noconfirm", "--onedir", "--windowed",
    "--name", "PigHoushCut",
    "--icon", $ico,
    "--workpath", (Join-Path $build "work"),
    "--distpath", $dist,
    "--specpath", $build,
    "--paths", $Root,
    "--hidden-import", "mpv",
    "--hidden-import", "onnxruntime",
    "--hidden-import", "faster_whisper",
    "--hidden-import", "ctranslate2",
    "--hidden-import", "av",
    "--hidden-import", "tokenizers",
    "--exclude-module", "PyInstaller",
    "--exclude-module", "rembg",
    "--exclude-module", "torch",
    "--exclude-module", "matplotlib",
    "--exclude-module", "pandas",
    "--exclude-module", "IPython",
    "--exclude-module", "pytest",
    "-y",
    (Join-Path $Root "app\main.py")
)
& $py -m PyInstaller @pyiArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败" }

# ---- 4. 资源补到 exe 旁边（roots.ROOT 认的就是这里）
# PyInstaller 的 PySide6 hook 会漏掉 imageformats 里的 qpng.dll（实测缺），
# 后果是包内 PNG 既读不了也存不了：logo、素材缩略图、抓帧截图全哑。这里整目录补一遍。
$pysideDir = (& $py -c "import PySide6, os; print(os.path.dirname(PySide6.__file__))").Trim()
$dstImg = Join-Path $appDir "_internal\PySide6\plugins\imageformats"
if (Test-Path (Join-Path $pysideDir "plugins\imageformats")) {
    New-Item -ItemType Directory -Force -Path $dstImg | Out-Null
    Copy-Item (Join-Path $pysideDir "plugins\imageformats\*") $dstImg -Force
}
Copy-Item (Join-Path $Root "assets") (Join-Path $appDir "assets") -Recurse -Force
New-Item -ItemType Directory -Force -Path (Join-Path $appDir "runtime\mpv") | Out-Null
Copy-Item (Join-Path $Root "runtime\mpv\libmpv-2.dll") (Join-Path $appDir "runtime\mpv\") -Force
New-Item -ItemType Directory -Force -Path (Join-Path $appDir "exports") | Out-Null
Copy-Item (Join-Path $Root "LICENSE") (Join-Path $appDir "LICENSE.txt") -Force
if (Test-Path (Join-Path $Root "THIRD-PARTY.md")) {
    Copy-Item (Join-Path $Root "THIRD-PARTY.md") (Join-Path $appDir "THIRD-PARTY.txt") -Force
}

# ---- 5. FFmpeg（默认带上，缺了首启会弹“缺少运行依赖”）
if (-not $NoFFmpeg) {
    if (-not (Test-Path (Join-Path $FFmpegDir "ffmpeg.exe"))) { throw "找不到 $FFmpegDir\ffmpeg.exe" }
    New-Item -ItemType Directory -Force -Path (Join-Path $appDir "runtime\ffmpeg\bin") | Out-Null
    Copy-Item (Join-Path $FFmpegDir "ffmpeg.exe"), (Join-Path $FFmpegDir "ffprobe.exe") (Join-Path $appDir "runtime\ffmpeg\bin\") -Force
    foreach ($f in @("LICENSE", "LICENSE.txt", "README.txt")) {
        $p = Join-Path (Split-Path $FFmpegDir -Parent) $f
        if (Test-Path $p) { Copy-Item $p (Join-Path $appDir "runtime\ffmpeg\") -Force }
    }
}

# ---- 6. 模型：不进包（1.9 GB），留空目录 + 说明，模型包单独下
New-Item -ItemType Directory -Force -Path (Join-Path $appDir "runtime\models") | Out-Null
@"
模型不随安装包分发（约 1.9 GB）。把模型包解压到本目录，结构如下：
  runtime\models\face\face_detection_yunet_2023mar.onnx
  runtime\models\vocals\Kim_Vocal_2.onnx
  runtime\models\whisper\small\   （faster-whisper 的 CTranslate2 模型目录）
  runtime\models\whisper\medium\
缺模型时程序照常剪辑/导出，只有右栏 AI 页对应卡片报缺。
"@ | Set-Content -Encoding utf8 (Join-Path $appDir "runtime\models\README.txt")

# ---- 7. 自检（windowed exe 没 stdout，用 PIGCUT_SELFTEST_OUT 落文件）
# PATH 里抹掉开发机的 ffmpeg，否则测到的永远是本机那份，包内自带的等于没验。
$selftestOut = Join-Path $build "selftest.txt"
$env:PIGCUT_SELFTEST_OUT = $selftestOut
$oldPath = $env:PATH
$env:PATH = (($oldPath -split ';') | Where-Object { $_ -and ($_ -notmatch 'ffmpeg') }) -join ';'
$exe = Join-Path $appDir "PigHoushCut.exe"
& $exe --selftest | Out-Null
$code = $LASTEXITCODE
$env:PATH = $oldPath
Remove-Item Env:PIGCUT_SELFTEST_OUT
Write-Host "----- 自检 exit=$code -----"
if (Test-Path $selftestOut) { Get-Content $selftestOut }
if ($code -ne 0) { Write-Warning "自检有缺项（多半是没放模型，属预期；FFmpeg/libmpv 缺了才算真失败）" }

# ---- 8. zip
if (-not $NoZip) {
    $zip = Join-Path $build ("PigHoushCut-{0}-win64.zip" -f $Version)
    if (Test-Path $zip) { Remove-Item -LiteralPath $zip -Force }
    Write-Host "打包 zip…（大文件，慢）"
    & tar -a -c -f $zip -C $appDir .
    Write-Host ("zip: {0}  {1:N1} MB" -f $zip, ((Get-Item $zip).Length / 1MB))
}

Write-Host "完成：$appDir"
