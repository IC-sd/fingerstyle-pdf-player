# 第三方组件

基础应用：Electron（MIT）、Vue（MIT）、PDF.js（Apache-2.0）、alphaTab 1.8.4（MPL-2.0）、Meta Steel Guitar 真实吉他录音（CC0-1.0）、SONiVOX 鼓组（Apache-2.0）、Bravura 字体（OFL-1.1）、OpenCV（Apache-2.0）、NumPy（BSD）、Pillow（HPND）、PyMuPDF/MuPDF（AGPL-3.0）。依赖保留原始授权声明；本地包附应用源码与 PyMuPDF、alphaTab 授权文本。若对外分发，需一并提供所用 AGPL 组件的对应源码。

alphaTab 1.8.4 的 Worklet 输出在构建时应用本地生命周期补丁：静默输入先启动，模块加载后再连接；停止、跳拍或销毁后丢弃迟到的启动回调。原始类摘录见 `backend/licenses/alphaTab-worklet-source.txt`，修改脚本见 `scripts/alphatab-worklet-patch.mjs`（MPL-2.0）；均随包提供。脚本核验上游类哈希，升级依赖时必须重新审查。对应上游完整源码：[v1.8.4](https://github.com/CoderLine/alphaTab/tree/v1.8.4/packages/alphatab/src/platform/javascript)。

同一构建补丁还在主界面及合成器 worker 中修复暂停位置：取消界面的拍首回跳，以音频已消费的位置同步合成器，并忽略暂停后的迟到播放回调。原始方法摘录见 `backend/licenses/alphaTab-pause-source.txt`；方法哈希和回归测试约束变更，遵循 MPL-2.0 并随包提供可复现的修改源码。

[PDF-to-GP5](https://github.com/F100Pilot/PDF-to-GP5/tree/260f8a407865d7baea9814278d42e9220625ef5b)（MIT，Copyright 2026 F100Pilot）：`backend/upstream_rhythm.py` 采用其 `rhythm.py`、`extract/rhythm_marks.py`、`extract/raster_tab.py` 的符干/符梁及节奏读取子集，含本地坐标适配。完整许可在 `backend/licenses/PDF-to-GP5-MIT.txt`，包内 `licenses/` 另附副本。`backend/printed_rhythm.py` 负责与现有识谱器衔接、双尺寸复核及有弧线依据的延音恢复。

[Meta Open Sound / Meta Steel Guitar](https://github.com/facebookincubator/Meta-open-sound/tree/251c0be57d5d1b3242b91f53e0cde62ab1cb42d9/systems/instruments/meta-steel-guitar)（CC0-1.0，固定 commit `251c0be57d5d1b3242b91f53e0cde62ab1cb42d9`）：音源采用 375 个真实钢弦吉他 OGG 源录音，发布包预解码为 PCM SF2，采用其按弦、音高及三档力度的 SFZ 映射。`scripts/build-steel-soundfont.py` 仅封装 SoundFont 容器，允许采样范围外使用同弦最近样本移调；差异与逐个样本哈希见 `public/soundfont/meta-steel-manifest.json`。完整 CC0 许可见 `public/soundfont/Meta-open-sound-CC0-LICENSE.txt`。只从 alphaTab 自带 SONiVOX 音源提取 Standard 鼓组的 32 个依赖录音，保留原始参数、预解码为 PCM 用于节拍器和拍弦，完整 Apache-2.0 许可与原始声明见 `public/soundfont/Sonivox-LICENSE.txt`。两份许可随应用分发。

旧 [GeneralUser GS](https://github.com/mrbumpy409/GeneralUser-GS/tree/684543d5e5efaef08d02be50dcda8d552478fa60) 与 SONiVOX 完整音源仅留在开发缓存 `.cache/reference/soundfont-legacy` 用于旧版对照，不随默认应用资源分发；各自许可保留在缓存中。

[pdf-score](https://github.com/M1ku666/pdf-score) 仅作功能研究参考，未复制其代码。

可选 [kk9293/guitar-tab-omr](https://huggingface.co/kk9293/guitar-tab-omr) 模型存放于本机 `.cache/models/`，不加入源码或基础可执行包。上游标记为 `other`，没有明确的统一开源许可；使用、再分发以前应核对上游条款。本应用独立实现权重适配器，未导入上游推理或训练代码。

1.7 发布音源在构建时以固定 alphaTab Vorbis 解码器预解码为 48 kHz/16-bit PCM SF2；统一 6 dB 转换余量并在播放器补偿。原始 OGG 哈希、转换后每段 PCM 哈希与量化误差保存在同一清单，无重采样或逐音归一化。
