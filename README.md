# bilibili-lecture-notes

B站学术讲座学习技能。输入 BV 号或 B 站视频 URL，生成讲座逐字稿，并据此产出学习笔记与行动计划。

## Features

- 拉取并保存原始字幕（带时间戳）
- 自动分段生成讲座逐字稿（段落起始时间戳）
- 检测课堂/讲座混合视频的分段边界
- 提供标准化 `SKILL.md` 工作流，便于在智能体中调用

## Repository Structure

```text
bilibili-lecture-notes/
  SKILL.md
  agents/
    openai.yaml
  scripts/
    process_bilibili_lecture.py
    detect_video_segments.py
```

## Requirements

- Python 3.9+
- `requests`

安装依赖：

```bash
pip install -r requirements.txt
```

## Quick Start

### 1) 生成讲座字幕与逐字稿

```bash
python scripts/process_bilibili_lecture.py <BV_ID_OR_URL> --outdir .
```

脚本会打印一行：

```text
RESULT_JSON:{"bvid":...,"title":...,"cid":...,"base_name":...,"files":{"raw_subtitle":"...","lecture_transcript":"..."}}
```

输出目录：

```text
bili_temp/<base_name>/
```

### 2) 检测混合视频分段（可选）

```bash
python scripts/detect_video_segments.py <BV_ID_OR_URL>
```

会输出 `RESULT_JSON`，包含 `classroom` / `lecture` 分段信息。

## Notes

- 优先从 `x/v2/dm/view` 获取字幕信息。
- 如无字幕，脚本会报错并退出。
- 脚本支持 `--start` / `--end`（秒）按时间范围过滤字幕。
- Cookie 默认读取路径：`~/.openclaw/workspace/bilibili_cookie.txt`。

## Publish To GitHub

在仓库根目录执行：

```bash
git init
git add .
git commit -m "chore: initial release of bilibili-lecture-notes skill"
git branch -M main
git remote add origin <YOUR_GITHUB_REPO_URL>
git push -u origin main
```

## License

MIT
