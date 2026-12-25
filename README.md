# OffSnip（离译）

> **100% 本地离线、不联网的 Windows 快捷键截图原位翻译 & 文字提取工具**  
> 基于 [Tangruwo/shiyi-overlay-trans](https://github.com/Tangruwo/shiyi-overlay-trans)（MIT）深度改造：加入本地 GGUF 翻译模型、GPU 推理端加速 OCR、原位无缝覆盖排版、超链接自动换色、全局快捷键与静默托盘后台运行。

## 核心亮点

- **完全离线、零联网**：内置 `llama.cpp` + 腾讯混元 `HY-MT1.5-1.8B` GGUF 本地翻译与 RapidOCR 本地识别，不依赖任何云端翻译接口，再也不用担心网络失败或 API 限额。
- **GPU 推理端深度加速 OCR**：
  - 自动发现本地 CUDA 12 / cuDNN 9 启用 `CUDAExecutionProvider`（无 GPU 自动回退至调优 CPU 线程模式）。
  - 识别网络按宽度 `(320/640/1280/2048/2560)` 静态分桶，消除 ORT CUDA 单槽 cuDNN 计划缓存抖动。
  - 支持图内融合 `ArgMax/ReduceMax` 识别模型，大幅降低 GPU→CPU 传输开销；去除小选区强制放大与无用方向分类器。
  - 实测（RTX 5060 Laptop）：常见软件界面/选区 **0.09s–0.18s**，整屏高密度英文文章 **0.23s–0.37s**。
- **原位无缝覆盖 & 排版对齐**：
  - 100% 不透明采样原文背景色，彻底遮盖英文不漏字，自动适配深色/浅色与高 DPI（125%/150%）。
  - 整批统一字号分档 + 邻居避让，杜绝字号忽大忽小、文字重叠或裁切；保守段落合并兼顾英文长文、双栏论文、侧边栏与软件菜单。
  - **超链接自动换色**：自动识别蓝/紫超链接（深色背景 `#58B4FF`、浅色背景 `#1A64D6`），并防止与下方灰色说明行误合并。
- **顺手的桌面交互**：
  - **静默托盘后台运行**：`python -m shiyi --tray` 启动即驻留右下角托盘，不抢焦不挡屏。
  - **单次 / 实时自由切换**：默认单次截图省算力；在浮动条、托盘菜单或主窗口可一键切为实时持续刷新。
  - **点击页面/超链接自动退出**：单次模式下点穿译文去点网页超链接或弹窗按钮时，点击照常生效且旧译文浮层自动退出（浮动条上 `点退: 开/关` 随时可切）。

## 全局快捷键

| 快捷键 | 功能 | 说明 |
| :--- | :--- | :--- |
| **`Alt+Q`** | **截图翻译** | 框选区域 → 原位不透明覆盖译文 + 悬浮操作条（复制译文 / 复制原文 / 提取文字 / 实时开关 / 点退开关 / 重截 / 关闭） |
| **`Alt+W`** | **提取文字** | 框选区域（支持中/英/混合）→ 秒出原文，后台同步补齐译文，可切换 **原文 / 译文 / 双语对照** 编辑或一键复制 |
| **`F6`** | **关闭浮层 / 切换持续翻译** | 有单次截图浮层时一键关闭；否则启动或停止持续翻译 |

> 快捷键可在运行生成的 `config.json` 中修改 `hotkey_screenshot_translate`、`hotkey_extract_text`、`hotkey_toggle_live`。

## 快速开始（Windows）

### 1. 安装 Python 依赖

```bash
pip install -r requirements.txt
```

如需 NVIDIA GPU 加速 OCR（推荐，需本机已装 CUDA 12 + cuDNN 9）：

```bash
pip uninstall -y onnxruntime
pip install onnxruntime-gpu==1.25.1
```

### 2. 准备本地离线翻译运行时与模型

大体积二进制与模型权重未包含在仓库中，请按目录放入即可自动发现：

1. 下载 [llama.cpp Windows Release](https://github.com/ggml-org/llama.cpp/releases)（推荐 Vulkan 或 CPU 版），将 `llama-server.exe` 及同目录 `.dll` 解压到：
   ```text
   data/llama/llama-server.exe
   ```
2. 下载 [HY-MT1.5-1.8B-Q4_K_M.gguf](https://huggingface.co/tencent/HY-MT1.5-1.8B)（或任意兼容的中文翻译 GGUF 模型）放入：
   ```text
   data/models/HY-MT1.5-1.8B-Q4_K_M.gguf
   ```

### 3. 启动

```bash
# 打开主界面
python -m shiyi

# 静默启动到系统托盘（推荐日常使用）
pythonw -m shiyi --tray
```

### 4. 运行测试

```bash
pytest tests/test_translation.py -v
```

## 致谢与许可

- 本项目基于 [Tangruwo/shiyi-overlay-trans](https://github.com/Tangruwo/shiyi-overlay-trans) 二次开发，延续原项目 [MIT License](LICENSE)。
- 离线翻译模型与推理引擎分别依赖腾讯混元 `HY-MT1.5`、`llama.cpp` 与 `RapidOCR / PaddleOCR`。
