#!/bin/bash
# ==========================================
# 来源: https://zhongpenggeo.github.io/gmt/2018/07/08/2_14_GMT%E7%BB%98%E5%88%B6%E7%B2%BE%E7%BE%8E%E5%9C%B0%E5%BD%A2%E5%9B%BE.html
# 标题: 2-14-GMT绘制精美地形图
# 说明: 用 grdgradient 生成光照梯度，再用 grdimage -I 叠加绘制带阴影的地形图（GMT 5 老语法）
# 关键技巧:
#   - grdgradient -A135 -Nt：西北光源、归一化梯度
#   - grdimage 用 -I 读取梯度文件实现山体阴影
#   - -Cetopo1.cpt 地形色标
# ==========================================
PS=Li.ps
RR=R82/90/42/45
JJ=JM18c
CPT=etopo1.cpt
GRD=Li_topo.grd
ILLU=topo.i
gmt grdgradient $GRD -A135 -Nt -G$ILLU
gmt grdimage $GRD -$RR -I$ILLU -Ba2 -BNWse -$JJ -C$CPT -V -P >$PS