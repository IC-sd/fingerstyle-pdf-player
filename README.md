# 弦间

本地六弦民谣指弹 PDF 练习播放器：矢量/图片六线谱识别、原谱高亮、框选循环、自定义速度、校正保存，以及泛音、反复和段落变速。

## 直接使用

已打包的 Windows 版本可双击 `release/弦间/弦间.exe` 启动。基础识谱与播放已内置，不需要安装 Node.js 或 Python。GitHub 源码仓库不含可执行程序，首次运行请按下方开发步骤准备环境。

导入或打开 PDF 后，默认范围是第1小节至最后一小节；可直接播放整首，或手动选段循环/变速。「选择整首歌曲」可恢复完整范围。查看原速、变调夹和调弦；时值完整的段落直接播放，需要估计节奏时先提示涉及的小节，明确同意后播放；对照原谱校正并确认后可用于跟弹。拖选靠近上下边缘会自动滚动，可连续跨页；Shift 点击也可扩展选区。空格播放/暂停，Esc 停止。

图片谱自动生成可编辑草稿，清晰谱支持数字、基本节奏与 `fret<touch>` 泛音。组合谱可利用五线谱节奏对应六线谱品位，附点和休止也会生成草稿。复杂或模糊谱仍可能识错，尚不能保证任意 PDF 一键完整还原。缺失时值只在播放副本中临时估计并明确提示；不会自动确认或改写原始识谱。未识别出内容、弦位冲突的段落仍须校正。模型结果也是草稿，置信度不代表正确率。

右侧可修改音符、拍号、独立声部、段落 BPM、变调夹、反复/结尾及 D.S./D.C./Fine/Coda；默认按纸面直行。边界可框建、拆分、合并、删除。音符、结构、边界和设置均支持撤销、重做及持久化修订历史，重启或重导入后仍可恢复旧版本。源 PDF 只读，可执行包数据在 `%APPDATA%/弦间`。

练习速度可选「按原谱变速」或「固定 BPM」。固定模式覆盖谱中的变速，BPM 按四分音符计。遇到段落变调夹时，播放音高随段落自动切换，数字谱仍显示原谱品位。练习设置会列出换夹位置。

遇到缺拍小节时，点试听提示中的小节号即可回到原谱对应位置，练习范围会保留。在「核对 / 修改音符」中可以先填入试听时值，对照原谱调整后再点「应用并确认这一小节」。图片谱中的滑音、装饰音、延音和复杂声部仍建议逐段核对。

支持预备拍、数字谱点击定位和特殊调弦。识别依据区分原谱标记、推测、缺失与人工校正；异常数字保留原位置，保存的数据不自动凑拍。

低清扫描谱用多种清晰度交叉核对数字、节奏和泛音；右侧「核对候选差异」可查看分歧。跨行、跨页延音要求同弦同品及两端连接弧，括号本身不作为延音依据。图片页首的调弦与变调夹文字会辅助预填，歧义项仍需确认。

当前为 `0.1.0-demo.8` 演示版本。打开乐谱后默认收起乐谱库、练习设置及校正工具，主要空间用于原谱。使用 Meta Open Sound 钢弦吉他真实录音，六弦独立采样、三档力度，保留自然余音及同弦止音，由 alphaTab 离线采样播放。

新版首次打开旧谱时会重新识别有原始快照、未编辑的乐谱。已经校正、调整边界或有修订历史的乐谱会保留原内容。可在练习设置里选择「识别选区未确认小节」应用新识谱器，已确认的音符会保留。见[识谱与播放验收](docs/score-accuracy.md)。

新版在长音中改变百分比或固定 BPM 时保留钢弦的余音。识谱器会检查完整符干，区分竖线和数字 1，并按 AH 标注所在的拍核对泛音触点。已校正的旧谱保留编辑历史。见[缺陷与验收要求](docs/defect-fixes.md)及[实测记录](docs/validation.md)。

## 开发与可选模型

需要 Node.js 22.13+、Python 3.11+：

```powershell
npm ci
python -m pip install -r requirements.txt
npm run setup:assets
npm run dev
```

仓库不包含播放音源。首次运行 `npm run setup:assets` 时，脚本从固定版本的 [Meta Open Sound](https://github.com/facebookincubator/Meta-open-sound/tree/251c0be57d5d1b3242b91f53e0cde62ab1cb42d9/systems/instruments/meta-steel-guitar) 下载约 26 MB 的钢弦吉他采样，校验文件后在本地生成约 280 MB 的音源，并从 alphaTab 依赖复制乐谱字体。已有完整音源时会直接复用，日常开发和播放可离线进行。用户 PDF、识谱缓存、模型权重与打包产物均不随仓库提交。真实乐谱回归测试依赖开发机上的样本，缺少本地样本时部分测试会跳过。

`npm run build` 后 `npm start`；`npm run build:worker` 后 `npm run package` 生成 Windows 包。

可选 `npm run setup:model` 下载约 194 MB 外部权重并准备运行库。界面选「本地模型识谱」，仅更新选区未确认小节，支持取消。其他环境可设置 `GUITAR_PYTHON`、`GUITAR_MODEL_DIR`；基础包不分发这些权重。

## 验证与文档

`npm test`；全谱库实际导入及首/中/尾发声：`npm run test:corpus-playback`；补充桌面检查：`npm run test:gaps`、`npm run test:research`、`npm run test:desktop`。逐份结果在 `test-results/playback-corpus/report.json`。固定人工参考对照支持 `python -B scripts/benchmark_scores.py --scores test-results/playback-corpus/scores`。输出与验证范围见 [设计](docs/design.md)、[规划复核与校验边界](docs/validation.md)、[功能逐项优化与开源选型](docs/feature-optimization.md)，第三方授权见 [THIRD_PARTY.md](THIRD_PARTY.md)。
