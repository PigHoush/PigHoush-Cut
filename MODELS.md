# AI 模型分包

主包（`PigHoushCut-<版本>-win64.zip`，约 412 MB）里**不放模型**：模型加起来 1.9 GB，且只有右栏 AI 页用得上，硬塞进主包会让所有人多下 1.4 GB。所以拆成两个可选包，放在同一个 Release 里。

| 包 | 内容 | 体积 | 谁需要 |
| --- | --- | --- | --- |
| `PigHoushCut-models-core-<版本>.zip` | 人脸检测（YuNet + haar 级联）、人声分离（Kim_Vocal_2）、字幕 small | 485.6 MB | 想用美颜 / 追脸 / 人声分离 / 自动字幕，**必装** |
| `PigHoushCut-models-medium-<版本>.zip` | 字幕 medium | 1348.1 MB | 长片、口播稿精度要求高，可选；比 small 慢 2–3 倍 |

## 怎么装

1. 把 zip **解压到 `PigHoushCut.exe` 所在的文件夹**（压缩包根就是 `runtime\models\...`，不用手搬文件）。
2. 解压后结构：

```
<安装目录>\runtime\models\face\face_detection_yunet_2023mar.onnx
<安装目录>\runtime\models\vocals\Kim_Vocal_2.onnx
<安装目录>\runtime\models\whisper\small\
<安装目录>\runtime\models\whisper\medium\      （只有装了 medium 包才有）
```

3. 核对：在安装目录执行

```powershell
.\PigHoushCut.exe --selftest
```

看到 `[OK  ] AI 模型包：美颜 / 追脸、人声分离、字幕（small 模型）` 和 `合计 8 项，缺 0 项` 就到位了。缺模型不影响剪辑与导出，只有 AI 页对应卡片会报缺。

## 校验

每个包旁边有 `.sha256` 文件（`<hash>  <文件名>`）：

```powershell
Get-FileHash .\PigHoushCut-models-core-<版本>.zip -Algorithm SHA256
```

## 自己重建

模型源文件在源码树的 `runtime\models\`（不随仓库分发）。有源件时一条命令出两个包 + 校验文件：

```powershell
pwsh -NoProfile -File tools\build_models.ps1 -Version <版本>
→ runtime\build_frozen\PigHoushCut-models-core-<版本>.zip
→ runtime\build_frozen\PigHoushCut-models-medium-<版本>.zip
```

脚本会把 faster-whisper 留下的 `.cache\huggingface` 下载元数据剔掉，并把「模型说明.txt」放进包根。

## 来源与许可

YuNet（OpenCV Zoo）、haar 级联（OpenCV）、Kim_Vocal_2（HuggingFace）、Whisper（OpenAI，MIT）—— 逐项许可见仓库 [THIRD-PARTY.md](THIRD-PARTY.md)。
