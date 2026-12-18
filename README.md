# GPUFree Music 3 Studio

在浏览器里填歌词和曲风，生成一到四个版本，试听、下载 MP3，或者复用上次的参数。网页使用中文，后台用 SQLite 排队，一次交给 ComfyUI 一首歌。音频由本机 MiniMax-Music3 生成，无需音乐 API Key。

这是从 [GPUFree 算力自由](https://www.gpufree.cn/) 单卡实例整理出来的应用层代码。公开版改用了相对路径、新示例和独立的前台启动脚本。模型和推理引擎由上游提供。仓库不含模型权重、实例数据或成品歌曲。

## 从一台空实例开始

在 [算力市场](https://www.gpufree.cn/market) 选择 Linux 开发实例。原机为单张 **L40S 48 GB**，基础镜像标注 PyTorch 2.3.1、CUDA 12.4.1、Python 3.10，实际推理另建了环境。L40 可以按下列步骤尝试，没有 L40 的实测数据。建议给代码、环境、下载缓存和音频预留 60 GB 以上可用空间，三份模型文件合计约 14.3 GB。

### 1. 检查驱动和数据盘

通过控制台的 JupyterLab 终端或 SSH 登录。以下示例用 Bash、Python 3.12 和支持 CUDA 13 的 NVIDIA 驱动。先核对 Python 和驱动，自带 Python 不合适时用已有的环境管理器另建环境。需要 git、curl、sha256sum、flock 和带 MP3 支持的 FFmpeg。

```bash
nvidia-smi
df -h /root/gpufree-data
python3.12 --version
for tool in git curl sha256sum flock ffmpeg; do command -v "$tool"; done
cd /root/gpufree-data
git clone https://github.com/yfge/gpufree-music3-studio.git
cd gpufree-music3-studio
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
```

### 2. 单独安装推理环境

```bash
git clone --depth 1 --branch v0.49.0 https://github.com/Comfy-Org/ComfyUI.git
python -m pip install torch==2.9.1 torchvision==0.24.1 torchaudio==2.9.1 --index-url https://download.pytorch.org/whl/cu130
python -m pip install -r ComfyUI/requirements.txt 'comfy-kitchen==0.2.44' aiohttp
python -m pip check
python - <<'PY'
import torch, comfy_kitchen as ck
print(torch.__version__, torch.version.cuda, torch.cuda.is_available())
assert torch.cuda.is_available()
print(torch.cuda.get_device_name(0))
print(ck.list_backends()["cuda"])
PY
```

原实例使用 580.126.09 驱动和 PyTorch 2.9.1+cu130，CUDA 后端显示 available=True、disabled=False。若驱动不兼容，改选合适的开发镜像或按 [PyTorch 安装说明](https://pytorch.org/get-started/previous-versions/) 选择兼容版本并重新验证。不要在容器里覆盖宿主机驱动。

[reference-cu130.txt](reference-cu130.txt) 记录原实例的 93 个包版本和对应 wheel 的 SHA-256，供排查差异。该清单依赖原有平台、Python ABI 和离线包，常规安装用上面的公开源命令。公开版安装步骤尚未在全新 GPU 实例上完整重跑。

### 3. 下载并校验模型

使用前阅读 [MiniMax-Music3 模型许可](https://huggingface.co/MiniMaxAI/MiniMax-Music3/blob/main/LICENSE)。模型取自 [Comfy-Org/MiniMax-Music-3](https://huggingface.co/Comfy-Org/MiniMax-Music-3/tree/main)，与 [ComfyUI 官方工作流](https://docs.comfy.org/tutorials/audio/minimax/minimax-music-3) 配套。

```bash
bash models.sh
```

| ComfyUI/models 下的目录 | 文件 |
| --- | --- |
| text_encoders | minimax_music3_text_encoder_pruned_int8_convrot.safetensors |
| diffusion_models | minimax_music3_dit_fp16.safetensors |
| vae | minimax_music3_dav.safetensors |

脚本会续传 .part 文件并校验 SHA-256。若自行下载了文件，按表放好后运行 `bash models.sh --check`。校验失败时先检查来源和文件大小，脚本不会直接覆盖同名模型。要复用已有 ComfyUI 目录，先导出绝对路径 `COMFY_DIR`，并把 `MUSIC_PYTHON` 设成已装好依赖的解释器绝对路径。

### 4. 启动并访问

```bash
bash start.sh
```

保持这个终端运行。启动脚本在本机 8188 启动 ComfyUI，在 7860 启动网页。另开一个本地终端，把控制台提供的 SSH 命令按下例加入端口转发参数，替换端口、用户名和地址。

```bash
ssh -N -L 7860:127.0.0.1:7860 -p SSH端口 用户名@实例地址
```

浏览器打开 [http://127.0.0.1:7860](http://127.0.0.1:7860)。页面显示在线后，选择「早班地铁」，设 35 秒、种子 42、一个版本，点击生成。检查播放、拖动波形和下载。再点「复用参数」，清空种子或改成 43，听第二版。35 秒是上限。

如需使用 [GPUFree 自定义端口](https://www.gpufree.cn/docs/guide/instance/open_port.html)，请先做好身份认证和访问限制，让带鉴权的代理转发至网页。控制台要求完成个人认证，关机后在「更多」设置端口，再开机启动服务。**不要对公网直开 ComfyUI 或无鉴权网页。** 浏览器标识仅用于区分作品，任何能访问网页的人都能消耗算力。默认不设置开机自启，重启后重新执行启动命令。按需实例用完记得关机。

### 5. 验收与排查

在实例内另开终端，进入同一个项目目录。

```bash
curl -fsS http://127.0.0.1:8188/system_stats
curl -fsS http://127.0.0.1:8188/object_info/MiniMaxMusic3TextEncode
curl -fsS http://127.0.0.1:8188/queue
.venv/bin/python music3.py --preset 1 --seconds 35 --seed 42
```

- 网页一直显示连接中，先确认上面两个查询有结果，再核对三个模型的目录、文件名和校验值。首次加载模型需要时间。
- 命令行直接向 ComfyUI 提交，绕过网页队列，适合空闲时验收。命令行作品直接写入磁盘，不进网页列表。
- 默认作品在 `data/output/audio/`，数据库在 `data/studio.sqlite3`。可在启动前设置 `MUSIC_DATA`，网页、命令行和推理端需共用这个目录。备份时一并保留数据库和音频。切换浏览器或清除站点数据会失去原浏览器的访问标识。
- 网页重启后会查 ComfyUI 历史和队列，找不到任务时尝试匹配已落盘的音频，否则标为中断。不要同时启动多个工作进程。
- 在装了 aiohttp 和 FFmpeg 的环境运行 `python -m unittest -v`。测试使用模拟的 ComfyUI 响应和真实的 SQLite、FFmpeg，覆盖模型检查、提交、会话隔离、任务中断、波形和音频访问。

## 实机记录

原部署把代码和模型放在系统盘，cu130 环境、数据库和输出放在数据盘。单独保存系统盘镜像会漏掉加速环境。上面的复现步骤把整个项目放在数据盘。

单卡 L40S，固定 12 秒测试样本，保持模型、工作流、CFG 和采样步数不变。cu128 环境记录为 62.75 秒，cu130 环境为 18.16 秒。两次生成的音频可能有差异，这组数据无法把变化单独归因于 CUDA 版本。不要据此推算所有歌曲或 L40 的速度。

## 来源与范围

[MiniMax](https://huggingface.co/MiniMaxAI/MiniMax-Music3) 提供模型，[ComfyUI](https://github.com/Comfy-Org/ComfyUI) 提供推理节点。workflow.json 是按实际使用的 ComfyUI Music 3 节点整理的 API 请求图，示例歌词和提示词已替换。需要拖入画布的工作流时，请使用官方模板库中的 MiniMax Music 3 Text to Music。模型与依赖分别遵循其上游许可。请使用有权使用的素材，发布时标明 AI 生成。
