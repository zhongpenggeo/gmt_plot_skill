#!/usr/bin/env python3
"""Shared visual acceptance/coverage contract.

``finalize.py`` and ``visual_inspect.py`` must agree on which items need a visual
checkoff.  Keeping the extraction here avoids a split-brain where the
inspector scaffolds three rows but the gate expects five.
"""


COVERAGE_OBSERVATIONS = {
    "PROJECTION": "核对经纬范围、投影族/形状和计划一致；看不出时保持 PENDING",
    "DATA_DOMAIN": "确认数据铺满显示区，没有大片 NaN、掩膜错位或空图",
    "CPT_COLORBAR": "核对色标上下限、方向、标签与对应数据图层 CPT 一致",
    "LEGEND_CONTENT": "核对图例条目文字、顺序、符号/颜色与 plan.items 一致",
    "SCALEBAR": "核对比例尺标注长度、位置与 plan 一致；plan.unit=true 时刻度必须带 km 等单位；不要反算单一物理公里真值",
    "RENDER_LOG": "确认 L1/L2/L3/L4 没有未解释的渲染期告警或命令偏差",
}


def _style_reference(plan):
    meta = plan.get("meta") if isinstance(plan, dict) else None
    if not isinstance(meta, dict):
        return ""
    value = meta.get("style_reference")
    values = value if isinstance(value, (list, tuple)) else [value]
    refs = [str(item).strip() for item in values
            if item is not None and str(item).strip()]
    return "、".join(dict.fromkeys(refs))


def _required_observations(source, requirement, kinds, check, style_reference=""):
    observations = []
    if source == "acceptance":
        observations.append(f"对照 request/plan 判定：{requirement}")
    elif source == "coverage":
        observations.append(f"该覆盖盲区必须由图上证据销号：{requirement}")
    for kind in kinds:
        text = COVERAGE_OBSERVATIONS.get(str(kind))
        if text:
            observations.append(text)
    check_type = check.get("type") if isinstance(check, dict) else None
    if check_type == "relation":
        observations.append("确认两个元素的实际相对位置/间距符合声明的 relation")
    if style_reference:
        observations.append(
            f"对照风格/版式参考图 `{style_reference}`：检查配色、字体、边框、"
            "组件位置与疏密；用户文字需求优先，不要求复刻参考图内容")
    observations.append("确认局部图内无裁切、遮挡、空白或不可读文字")
    return list(dict.fromkeys(observations))


def _coverage_requirements(plan, defects):
    visual_ids = []
    acceptance = {}
    for item in plan.get("acceptance") or []:
        if not isinstance(item, dict):
            continue
        check = item.get("check")
        if not isinstance(check, dict) or check.get("type") != "visual":
            continue
        item_id = str(item.get("id", "?"))
        visual_ids.append(item_id)
        acceptance[item_id] = {
            "text": str(item.get("text") or "").strip(),
            "check": check if isinstance(check, dict) else {},
        }

    coverage_required = set()
    coverage_by_id = {}
    for item in defects.get("coverage") or []:
        if not isinstance(item, dict):
            continue
        if item.get("status") not in {"visual_only", "unverified"}:
            continue
        required = item.get("requires_visual")
        targets = []
        if required == "all_visual":
            targets = list(visual_ids)
        elif isinstance(required, str):
            targets = [required]
        elif isinstance(required, (list, tuple)):
            for value in required:
                value = str(value)
                if value == "all_visual":
                    targets.extend(visual_ids)
                else:
                    targets.append(value)
        if not targets:
            kind = str(item.get("kind") or "COVERAGE")
            targets = ["COV_" + kind]
        for target in targets:
            coverage_required.add(target)
            coverage_by_id.setdefault(target, []).append(item)

    required = list(dict.fromkeys(visual_ids))
    for item_id in sorted(coverage_required):
        if item_id not in required:
            required.append(item_id)

    style_reference = _style_reference(plan)
    items = []
    for item_id in required:
        coverage = coverage_by_id.get(item_id, [])
        kinds = [str(c.get("kind")) for c in coverage if c.get("kind")]
        accepted = acceptance.get(item_id) or {}
        text = accepted.get("text")
        if not text:
            if kinds:
                text = "视觉销号覆盖盲区：" + ", ".join(kinds)
            else:
                text = "视觉销号项"
        check = accepted.get("check") or {}
        source = "acceptance" if item_id in acceptance else "coverage"
        items.append({
            "id": item_id,
            "source": source,
            "requirement": text,
            "coverage_kinds": sorted(set(kinds)),
            "check": check,
            "required_observations": _required_observations(
                source, text, sorted(set(kinds)), check, style_reference),
        })
    return {
        "visual_ids": visual_ids,
        "coverage_required": sorted(coverage_required),
        "required": required,
        "items": items,
    }


def build_contract(plan, defects):
    """Return the canonical visual contract for a plan and defects report."""
    return _coverage_requirements(plan or {}, defects or {})
