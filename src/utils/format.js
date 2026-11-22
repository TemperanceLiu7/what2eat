/** 时间与投票文案的格式化工具（纯函数，不依赖任何数据源）。 */

/** 时间戳 → 「刚刚 / 5 分钟前 / 3 小时前 / 11月8日 20:58」 */
export function fmtTime(ts) {
  const diff = Date.now() - ts
  if (diff < 60 * 1000) return '刚刚'
  if (diff < 3600 * 1000) return `${Math.floor(diff / 60000)} 分钟前`
  if (diff < 86400 * 1000) return `${Math.floor(diff / 3600000)} 小时前`
  const d = new Date(ts)
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getMonth() + 1}月${d.getDate()}日 ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** 过半所需票数：floor(目标人数 / 2) + 1 */
export const votesNeeded = (targetCount) => Math.floor(Number(targetCount) / 2) + 1

/** 投票状态 → 徽标文案 */
export const voteStatusText = (vote) =>
  ({ ongoing: '进行中', passed: '通过 · 去吃', rejected: '未通过 · 算了', expired: '已截止' })[
    vote.status
  ] || '进行中'
