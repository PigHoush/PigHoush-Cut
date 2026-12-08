# P3 AI 冒烟用的中文素材：系统中文语音 → 3 句台词 + 静音间隔 → 带音轨的「两场景」小视频
# 产物只落在 runtime\cache\ai_test\，不进工程、不进导出。

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Dir = Join-Path $Root 'runtime\cache\ai_test'
New-Item -ItemType Directory -Force -Path $Dir | Out-Null

Add-Type -AssemblyName System.Speech
$Lines = @(
    '这黄瓜是你从后院摘的吗',
    '呃 那个 我就是进来看看而已',
    '门开着 我就进来了嘛'
)
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('Microsoft Huihui')
$s.Rate = 0
$i = 0
foreach ($t in $Lines) {
    $i++
    $s.SetOutputToWaveFile((Join-Path $Dir ("line$i.wav")))
    $s.Speak($t)
    Write-Host ("line$i : " + $t)
}
$s.Dispose()

$ff = if ($env:PIGCUT_FFMPEG) { $env:PIGCUT_FFMPEG } else { 'ffmpeg' }
$line1 = Join-Path $Dir 'line1.wav'
$line2 = Join-Path $Dir 'line2.wav'
$line3 = Join-Path $Dir 'line3.wav'
$voice = Join-Path $Dir 'voice.wav'

# 句1 + 1.2s 静音 + 句2 + 0.9s 静音 + 句3，统一 16k mono
& $ff -y -v error -i $line1 -i $line2 -i $line3 -f lavfi -t 1.2 -i anullsrc=r=16000:cl=mono `
    -f lavfi -t 0.9 -i anullsrc=r=16000:cl=mono -filter_complex `
    "[0:a]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a0];[1:a]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a1];[2:a]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a2];[a0][3:a][a1][4:a][a2]concat=n=5:v=0:a=1[out]" `
    -map "[out]" -c:a pcm_s16le $voice

# 两段不同色的画面（4s + 6s）拼成 10s，挂上面的音轨 → 场景检测应当切出 1 个内部切点
$video = Join-Path $Dir 'scene_demo.mp4'
& $ff -y -v error -f lavfi -t 4 -i "color=c=0x2C3E5A:s=1280x720:r=25" `
    -f lavfi -t 6 -i "color=c=0x8A5A2C:s=1280x720:r=25" -i $voice -filter_complex `
    "[0:v][1:v]concat=n=2:v=1:a=0[v];[2:a]aresample=16000,aformat=sample_fmts=s16:channel_layouts=mono[a]" `
    -map "[v]" -map "[a]" -t 10 -c:v libx264 -pix_fmt yuv420p -c:a aac -b:a 96k $video

Get-ChildItem $Dir | Select-Object Name, @{n='MB'; e={[math]::Round($_.Length / 1MB, 2)}}
& $ff -v error -i $voice -f null - 2>&1 | Out-Null
Write-Host ('voice: ' + (Join-Path $Dir 'voice.wav'))
Write-Host ('video: ' + $video)
