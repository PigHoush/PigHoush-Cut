param(
    [string]$Root = "D:\PigHoush Tools\PigHoush Cut",
    [int]$TimeoutSec = 180
)
$ErrorActionPreference = "Continue"
$py = Join-Path $Root "runtime\editor-python\Scripts\python.exe"
$out = Join-Path $Root "runtime\cache\_bugscan_all"
New-Item -ItemType Directory -Force -Path $out | Out-Null
$summary = Join-Path $out "_summary.txt"
"=== 全量回归 $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===" | Set-Content -Encoding utf8 $summary
$env:PIGCUT_NO_PROXY = "1"
$env:PIGCUT_NO_RECOVER = "1"
# v0.7.111：跑批里没人点“未保存修改”模态框，不跳过就会挂在 close()（以前的“退出卡死”）
$env:PIGCUT_NO_CONFIRM = "1"
$env:PIGCUT_THEME = "dark"
$env:OPENCV_LOG_LEVEL = "ERROR"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONPATH = $Root
# 2026-12-15：退出期卡死兜底。os._exit 在 Windows 上走 ExitProcess，会逐个 DLL
# 跑 DLL_PROCESS_DETACH；进程里挂着 libmpv / Qt / 音频栈时偶尔互相等待，表现是
# 「断言全过、结果行打出、进程不退」，每份吃掉一个超时周期（第三轮 4 份 ≈ 20 分钟）。
# tools\_pigsites\sitecustomize.py 把 os._exit 换成 TerminateProcess，跳过 DLL 卸载。
$env:PIGCUT_FAST_EXIT = "1"
$env:PYTHONPATH = $Root + ";" + (Join-Path $Root "tools\_pigsites")
$env:PATH = "C:\Users\Lemonkalily\Tools\ffmpeg-9.0.2\bin;" + $env:PATH
$cases = Get-ChildItem (Join-Path $Root "tools") -Filter "*.py" |
    Where-Object { $_.Name -match "^_(smoke|test)_" } | Sort-Object Name
# 2026-12-14：跑批前先把公用样片补齐。runtime/cache 会被 --clean-cache 清空，
# 一清完 _smoke_export / _smoke_tmpl / _smoke_kf / _smoke_smart_track 就整片变红，
# 看上去像产品坏了，其实只是素材没了。_make_fixtures.py 按用例实际读取的规格重建。
$mk = Join-Path $Root "tools\_make_fixtures.py"
# 2026-12-14：_diag_vocals/sample_60_30.wav 必须从「有对白的成片」里截，
# 不设 PIGCUT_SAMPLE 时 _make_fixtures 会跳过它，_smoke_v0780 就整份红。
# 这里在样片存在时自动带上，脚本可以反复跑。
$sample = "C:\Users\Lemonkalily\Desktop\AI项目文件\AI短剧项目\成片\无字幕\20(无字幕).mp4"
if ((Test-Path -LiteralPath $sample) -and -not $env:PIGCUT_SAMPLE) {
    $env:PIGCUT_SAMPLE = $sample
}
if (Test-Path $mk) {
    Write-Host "补齐回归素材…" -ForegroundColor Cyan
    & $py $mk *> (Join-Path $out "_fixtures.log")
}
$i = 0
foreach ($c in $cases) {
    $i++
    $log = Join-Path $out ($c.BaseName + ".out.txt")
    $t0 = Get-Date
    # 2026-12-14：超时只重试一次。实测 _smoke_export_extra / _smoke_sound 在批次里偶然
    # 挂到 180s（同期有 tela 渲染、ffmpeg 抢 IO），单跑 3s / 十几秒就过了；
    # 一次抖动不该让用例永久标红，重试也超时才算真挂。
    $tries = 1
    # 2026-12-15：重试/超时不许在汇总里消失。以前第一次超时、第二次通过，
    # 汇总只写 exit=0 和一个大秒数，看上去像「这个用例本来就慢」，
    # 实际卡死被藏掉了。现在把超时次数和最终码都写进同一行。
    $note = ""
    for ($k = 1; $k -le $tries + 1; $k++) {
        try {
            $p = Start-Process -FilePath $py -ArgumentList @("`"$($c.FullName)`"") `
                -WorkingDirectory $Root -RedirectStandardOutput $log `
                -RedirectStandardError ($log + ".err") -PassThru -NoNewWindow
            if (-not $p.WaitForExit($TimeoutSec * 1000)) {
                $p.Kill($true)
                $code = "TIMEOUT"
                $note += " 超时x$k"
                Write-Host "  超时，重试 $($c.BaseName)" -ForegroundColor Yellow
                continue
            } else {
                $code = $p.ExitCode
                if ($note) { $note += " 重试通过" }
                break
            }
        } catch {
            $code = "ERROR"
            break
        }
    }
    $sec = [int]((Get-Date) - $t0).TotalSeconds
    "[$i/$($cases.Count)] $($c.BaseName) exit=$code ${sec}s$note" | Add-Content -Encoding utf8 $summary
}
"TOTAL $($cases.Count) DONE" | Add-Content -Encoding utf8 $summary
"DONE" | Add-Content -Encoding utf8 $summary
