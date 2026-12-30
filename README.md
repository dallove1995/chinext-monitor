# 创业板指企稳检测（每日 → 企业微信）

每个交易日 A 股收盘后，自动检测创业板指(399006)是否企稳回升，把结果推到企业微信群。

## 检测内容（两套信号合一）

**① 右侧企稳（创业板指 399006）**

| 维度 | 信号 | 阈值 |
|---|---|---|
| 价格结构 | 守 20/60 日低点 | 收盘 > 滚动低点 |
| 均线 | 站上 MA20 三日不回破 | 连续 3 日收盘 > MA20 |
| 均线 | 站上 MA60 / MA20>MA60 | 趋势确认 |
| 量能 | 放量 | 当日量 > 前 5 日均量 × 1.5 |
| 情绪 | 涨停 / 跌停 / 最高连板 | 东财涨停/跌停池 |

**② 风格轮动比值（创业板50 399673 ÷ 红利低波100 930955）**

| 比值区间 | 判定 | 动作 |
|---|---|---|
| ≥ 0.28 | 高区 | 换红利低波 |
| 0.17 ~ 0.28 | 中间区 | 持币等待 |
| ≤ 0.17 | 低区 | 阶梯买入（0.17/0.15/0.13 三档） |

综合判定 = 比值区间 + 右侧企稳叠加：低区且右侧确认 → 加仓；低区但右侧未确认 → 轻仓试探；中间区 → 持币。

## 目录

```
check_chinext.py            # 主脚本（纯标准库，零依赖）
.github/workflows/daily.yml # GitHub Actions 定时任务
requirements.txt            # 可选：akshare（涨跌家数）
```

## 部署到 GitHub Actions

1. **建群机器人**：企业微信 → 某个群 → 群机器人 → 添加 → 复制 Webhook 地址（形如
   `https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxx`）。
2. 把本项目推到 GitHub 仓库（新建仓库或 push 到现有仓库）。
3. GitHub 仓库 → **Settings → Secrets and variables → Actions → New repository secret**：
   - Name 填 `WECOM_WEBHOOK`
   - Secret 填上一步的 Webhook 完整地址
   - Name 填 `HITHINK_FINANCE_API_KEY`，Secret 填同花顺金融数据 API Key（https://fuyao.aicubes.cn/admin/）
4. 默认已开启定时（北京时间工作日 16:30）。也可在 **Actions** 页手动点
   **Run workflow** 立即测试一次。

> 若用 Gitee，把 `.github/workflows/daily.yml` 换成 Gitee Go 流水线，脚本本身不变。

## 本地测试（dry-run，不推送）

```bash
python3 check_chinext.py            # 打印消息，不推送
WECOM_WEBHOOK=https://qyapi.weixin.qq.com/... python3 check_chinext.py   # 真实推送
```

## 改阈值

编辑 `check_chinext.py` 顶部：
- `CONF`：创业板指右侧信号（放量倍数、MA 确认天数、涨跌停健康线）
- `RATIO_CONF`：比值轮动（买入档 0.17/0.15/0.13、换红利阈值 0.28、分位窗口 1500 日）

> 数据源：创业板指/创业板50 走同花顺金融数据 API（`hithink-finance` CLI，失败自动回退腾讯/新浪）；红利低波100 走东财（该指数同花顺 API 未覆盖）。
> 同花顺指数历史接口只提供近 5 个自然年，比值分位窗口实际约 1200 个交易日（不是 1500），消息里会显示实际窗口。
