# wenxian · 文献日报

材料 / 催化 / 有机合成方向的每日文献速览，分三栏（A 催化 · B 材料合成 · C 有机合成）各选 5 篇，六维打分，栏内排名。

**站点**：<https://xia1137.github.io/daily-lit-digest/>
**最新一期**：<https://xia1137.github.io/daily-lit-digest/2026-12-05.html>

## 目录

```
├── index.html                 归档首页（按日期倒序）
├── YYYY-MM-DD.html            当天日报（单文件，可单独转发/存档）
├── digests/YYYY-MM-DD.md      当天 Markdown 原文（唯一数据源）
├── data/YYYY-MM-DD.json       结构化数据
├── data/index.json            归档索引
├── data/dois.json             编号 → DOI 映射
├── scripts/
│   ├── build.py               Markdown → 静态页面（纯标准库）
│   ├── style.css              页面样式
│   ├── template-day.html      日报模板
│   └── template-index.html    归档模板
└── .github/ci/build.yml       CI 配置参考（未启用）
```

## 更新一期

把新的 `YYYY-MM-DD.md` 放进 `digests/`，运行 `site/_push.ps1` 重建并推送。
本地手动重建：

```bash
python scripts/build.py --digests digests --templates scripts --dois data/dois.json --out .
```

## 说明

- 分数为六维加权合计（主题 35 / 方法 20 / 期刊 15 / 网络 10 / 应用 10 / 存档 10），**只在栏内可比**
- 内容为摘要级速览，未做全文精读与事实核实；需要精读卡时报编号（A1–C5）
- 页面纯静态，无服务器、无外部依赖

## 来源

由 `nature-literature-pipeline` 工作流生成：OpenAlex（期刊 ISSN 白名单）+ arXiv，30 天窗口，45 篇候选。
