# Director Craft Framework

导演式 AI 视频提示词技能。它把小说、剧情、剧本、分镜需求转成可直接投喂视频生成工具的导演式自然语言提示词。

## 适合做什么

- 小说、剧情、剧本转视频分镜提示词。
- 镜头、景别、机位、构图、光影、运镜设计。
- 人物微表演、对白声画调度、动作戏、追逐、可见特效描述。
- 把“电影感、震撼、热血、唯美”等空泛词改成摄像机能拍到的身体、空间、光、动作、声音和环境反馈。

## 核心文件

- `SKILL.md`：技能主入口。
- `references/research/`：分镜、光影、运镜、剧本桥接、输出风格、人物表演、动作 VFX、平台投喂整理等研究摘要。
- `test-prompts.json`：测试提示词样例。

## 安装

```powershell
Copy-Item -Recurse . "$env:USERPROFILE\.codex\skills\director-craft-framework"
```

## 使用示例

```text
使用 director-craft-framework，把下面这段小说生成导演式 AI 视频提示词：……
```

## 公开版说明

本仓库只保留技能主体和轻量研究摘要，不包含原始素材、视频、转写、图片型 PDF 或私有缓存。
