# 领域分类与案例检索

`pattern-catalog.json` 解决“用什么版式/渲染路线”；本文件解决“这是哪类地学图、
有没有已验证案例、数据格式是什么”。两者是不同维度，不能互相替代。

## 查询

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/case_search.py --domain seismology
python3 ${CLAUDE_SKILL_DIR}/scripts/case_search.py --subtype focal_mechanism --format meca
python3 ${CLAUDE_SKILL_DIR}/scripts/case_search.py --query 波形 --limit 3
python3 ${CLAUDE_SKILL_DIR}/scripts/case_search.py --show seismology_global
python3 ${CLAUDE_SKILL_DIR}/scripts/case_search.py --validate
```

## 检索流程

1. 一级领域：`general`、`geology`、`seismology`、`geodesy`、`geophysics`、`geography`。
2. 二级图型：例如 `focal_mechanism`、`waveform`、`phase_pick`、`gps_velocity`、
   `lithology_map`、`gravity_map`。
3. 数据格式契约：用 `gmt_plot-plot/scripts/detect_format.py` 得到 `format`。
4. 用 `case_search.py` 过滤，优先 `status=verified`，再读 `source` 和 `read`。
5. 用 `route.py --show <pattern>` 得到 plan skeleton 和 pitfalls。

## 返回内容

每个 case 都带：

- `domain` / `subtype`：可多标签，不强制单一目录树。
- `pattern_id`：实际渲染路线。
- `formats`：必须一起检查的数据契约。
- `source`：`plan_example`、`template` 或 `guide`。
- `read`：除 source 外必须打开的指南/格式文档。
- `difficulty`、`status`、`quality`：用于排序和保守选择。

硬规则：复杂案例至少返回一个已验证基线；没有匹配时不要编造案例，回到
`route.py` 的 pattern skeleton 和对应格式契约。
