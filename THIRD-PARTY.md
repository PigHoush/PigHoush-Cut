# 第三方组件与许可

PigHoush Cut 本体以 **MIT** 发布（见 [LICENSE](LICENSE)）。程序运行时调用、并在免安装包里分发的第三方组件另有各自的许可，列在下面。

**分发包里放的不只是我的代码。** 下载 `PigHoushCut-*-win64.zip` 就等于同时收到了下列组件，请一并遵守它们的条款。凡 GPL/LGPL 组件，源码获取方式都写在本文件末尾。

## 一、随免安装包分发的组件

| 组件 | 版本 | 许可 | 在本项目里的用途 | 分发形式 |
| --- | --- | --- | --- | --- |
| FFmpeg（gyan.dev `full` 构建） | 9.0.2 | **GPLv3**（该构建启用了 `--enable-gpl` 与 x264/x265 等） | 所有解码/编码、滤镜链、导出、抽帧、波形 | `runtime/ffmpeg/bin/ffmpeg.exe`、`ffprobe.exe` |
| libmpv（mpv 官方 Windows 构建） | 0.42.0-38-gbcde6b93c | **GPLv2+**（官方构建未开 `--enable-lgpl`） | 预览画面播放（`python-mpv` 通过它解码显示） | `runtime/mpv/libmpv-2.dll` |
| Qt 6 / PySide6 | 6.12.0 | **LGPLv3**（Qt 开源版） | 整个界面、控件、事件循环 | PyInstaller 打进 `_internal/PySide6` |
| shiboken6 | 6.12.0 | LGPLv3 | PySide6 的绑定层 | 同上 |
| PyAV（`av`） | 19.0.2 | BSD-3-Clause（其内置 FFmpeg 库各自遵循 FFmpeg 的 LGPL/GPL） | 音频解码（字幕/人声分离取样） | `_internal` |
| NumPy | 2.5.5 | BSD-3-Clause | 全工程的数组运算 | `_internal` |
| OpenCV（`opencv-python-headless`） | 5.1.0.95 | Apache-2.0（OpenCV 本体）/ MIT（打包脚本） | 图像处理、美颜、防抖、抠像 | `_internal` |
| Pillow | 13.0.0 | HPND（PIL 许可） | 缩略图、图片读写 | `_internal` |
| onnxruntime | 1.32.0 | MIT | 人脸检测、抠像、人声分离的推理 | `_internal` |
| faster-whisper | 1.2.1 | MIT | 语音转字幕 | `_internal` |
| CTranslate2 | 4.9.1 | MIT | faster-whisper 的推理后端 | `_internal` |
| tokenizers | 最新 | Apache-2.0 | faster-whisper 的分词 | `_internal` |
| python-mpv | 1.0.8 | MIT | libmpv 的 Python 绑定 | `_internal` |

## 二、模型（单独下载，不进主包）

| 模型 | 许可 | 用途 |
| --- | --- | --- |
| YuNet 人脸检测（`face_detection_yunet_2023mar.onnx`，OpenCV Zoo） | MIT | 美颜 / 追脸 / 打码 |
| Kim_Vocal_2（`Kim_Vocal_2.onnx`） | 见其 Hugging Face 模型页（作者声明可自由使用，商用前请自行确认） | 人声分离 |
| Whisper（`small` / `medium`，CTranslate2 格式） | MIT（OpenAI Whisper 权重） | 语音转字幕 |

模型权重不改变本项目的 MIT 许可，也不受本文件约束；它们的条款以各自发布页为准。

## 三、GPL / LGPL 组件的源码获取

分发 GPL/LGPL 二进制时，必须能让接收者拿到对应源码。本项目不修改这些组件，用的都是上游原始构建：

- **FFmpeg 9.0.2**：源码 <https://ffmpeg.org/releases/>（对应版本 tarball）；本包用的 Windows 构建来自 <https://www.gyan.dev/ffmpeg/builds/>，其构建脚本与配置在该页面公开。包内 `runtime/ffmpeg/LICENSE`、`runtime/ffmpeg/README.txt` 为该构建自带的许可与说明原文。
- **libmpv 0.42.0**：源码 <https://github.com/mpv-player/mpv>（tag `v0.42.0`），Windows 构建 <https://github.com/shinchiro/mpv-winbuild-cmake>。
- **Qt 6.12 / PySide6 6.12**：源码 <https://download.qt.io/official_releases/qt/> 与 <https://code.qt.io/cgit/pyside/pyside-setup.git/>。LGPLv3 允许替换这些库：`_internal/PySide6` 下的 DLL 可整体替换为你自行编译的同版本，程序无需重新签名即可运行——这就是 LGPL 要求的“可重新链接”。

如需上述任一组件的完整源码副本（例如离线环境），在仓库开 issue 说明，我会打包对应版本源码或给出可长期访问的镜像地址。

## 四、本项目自己的许可

`app/`、`tools/`、`assets/`（不含第三方字体/LUT 时）中的代码与素材为 MIT，见 [LICENSE](LICENSE)。引用请署名 **PigHoush Studio**。
