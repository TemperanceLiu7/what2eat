/**
 * 就餐来源：与后端 shops.type 的取值一一对应。
 * 末尾两个「我想吃 / 吃过」是跟个人数据挂钩的伪来源（后端按登录用户过滤）：
 *   我想吃 = 点赞 + 收藏过的菜；吃过 = 自己打卡/记录里关联过的菜
 */
export const SOURCES = [
  { key: 'all', label: '全部', emoji: '🎲' },
  { key: 'canteen', label: '食堂', emoji: '🍚' },
  { key: 'takeout', label: '外卖', emoji: '🛵' },
  { key: 'restaurant', label: '饭店', emoji: '🍽️' },
  { key: 'night', label: '小摊', emoji: '🌙' },
  { key: 'wanted', label: '我想吃', emoji: '❤️' },
  { key: 'eaten', label: '吃过', emoji: '🥢' },
]

/** 需要登录才能用的来源 */
export const PERSONAL_SOURCES = ['wanted', 'eaten']
