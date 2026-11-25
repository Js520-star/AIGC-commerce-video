# AI 演员表情导演 Skill

把一段情节、人物情绪要求或已有图生视频提示词，转化为连续、真实、克制、符合电影演员表演逻辑的面部表情与身体微动作提示词。

主要适配 Seedance、可灵等国内图生视频模型，也可作为豆包、DeepSeek 等通用大模型的提示词生成规范。

## 它能做什么

- 把抽象情绪拆成眼神、眉眼、嘴角、呼吸、吞咽、头部与身体微动作。
- 根据时长编排明确时间轴，控制每个阶段的动作密度。
- 设计起始基准、认知触发、情绪裂缝、相反冲动、假性恢复和最终物理落点。
- 分析首帧图是否适合图生视频，并指出会降低成功率的问题。
- 优化已有提示词，输出可以直接粘贴到图生视频模型的完整提示词。

## 两种使用方式

### 通用大模型

下载根目录的 `AI演员表情导演-单文件完整版.md`，上传到豆包、DeepSeek 或其他支持文件的对话模型中，然后提供情节、时长、目标模型和首帧图。

### 原生 Skill

下载整个仓库，保留以下结构，将 `ai-actor-expression-director` 文件夹放入工具支持的 Skills 目录：

```text
ai-actor-expression-director/
├── SKILL.md
└── references/
    ├── microexpression-library.md
    └── first-frame-preflight.md
```

## 推荐输入

```text
模型：可灵 / Seedance
模式：图生视频
时长：10 秒 / 15 秒
首帧：已提供
情节：人物看见或听见了什么
起始状态：镜头开始时的状态
情绪变化：希望经历的情绪弧线
最终落点：镜头最后停在哪里
台词：无 / 具体台词
必须避免：不希望出现的动作
```

如果提供了首帧图，先让 Skill 判断它是否适合承载这段表演，再生成视频提示词，通常更省生成次数。

## 下载

- 夸克网盘：[https://pan.quark.cn/s/5d65d9679f9b?pwd=ZAeK](https://pan.quark.cn/s/5d65d9679f9b?pwd=ZAeK)，提取码：`ZAeK`
- GitHub：[https://github.com/l1179909920/ai-actor-expression-director](https://github.com/l1179909920/ai-actor-expression-director)

夸克网盘适合直接下载完整压缩包；GitHub 适合查看文件结构、获取更新或使用“Code → Download ZIP”下载。
