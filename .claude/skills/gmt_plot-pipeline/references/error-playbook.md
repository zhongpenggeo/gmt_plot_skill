# 错误修复手册

这份 playbook 只覆盖**已经观测到或已由签名验证**的错误族；未知错误仍然先查
`api_doc.py`/`gmt <module> -?`，再交给 LLM/agent。不要把规则当成万能补丁。

## 查询

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/error_lookup.py \
  --message "TypeError: legend() got an unexpected keyword argument 'no_clip'" \
  --module pygmt.Figure.legend

python3 ${CLAUDE_SKILL_DIR}/scripts/error_lookup.py \
  --message "ValueError: could not convert string to float: 'BJFS'" \
  --module np.loadtxt --json

python3 ${CLAUDE_SKILL_DIR}/scripts/error_lookup.py --list
python3 ${CLAUDE_SKILL_DIR}/scripts/error_lookup.py --validate
python3 ${CLAUDE_SKILL_DIR}/scripts/error_lookup.py --self-test
```

## 使用顺序

1. 先读原始 traceback 和底层 GMT `ERROR`，不要只截最后一行。
2. 用模块名 + 错误消息查 playbook。
3. 命中后按 `repair.instruction` 修改，再只做一次最小验证。
4. 未命中时查 help/doc；不要连续试参数矩阵。
5. 修好后记录错误族、环境版本、案例和验证结果；新规则先经最小复现再加入。

## 分层

- `api`：参数名/参数是否存在。
- `data`：表头、站名、分段、文件路径。
- `dependency`：xarray backend、缺失库。
- `type`：numpy/xarray/PyGMT 对象类型不匹配。
- `gmt-option`：投影、区域、模块选项语义。

视觉布局修复仍由 plan 的修补规则处理；本 playbook 不替代视觉反馈循环。
