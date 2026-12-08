import { ApiError, clearTokens, del, get, post, setTokens } from './client'
import { messageOf } from './errors'

/**
 * 接口契约层：页面只认这里的函数，不直接碰 HTTP。
 *
 *   const dish = await pickRandom('canteen')
 *
 * 后端地址由构建时的环境变量决定（见 .env.example）：
 *   VITE_API_BASE=https://api.example.com/api
 */

/**
 * 契约里「返回 { ok, message }」的那批接口（核验 / 打卡 / 投票）：
 * 失败不向外抛，转成 { ok:false, message, code } 返回，
 * 页面里的 `if (!res.ok) toast(res.message)` 照旧能用。
 */
async function asResult(task, extra) {
  try {
    const res = await task()
    return { ok: true, message: res.message || '操作成功', ...(extra ? extra(res) : {}) }
  } catch (err) {
    return {
      ok: false,
      message: messageOf(err),
      code: err instanceof ApiError ? err.code : 'UNKNOWN',
    }
  }
}

// ---------------------------------------------------------------------------
// 真实接口实现（Django / DRF）
// ---------------------------------------------------------------------------

const http = {
  // 学号 + 姓名 + 学院 三重核验，成功后端直接下发登录态
  verifyStudent({ studentId, name, college } = {}) {
    return asResult(
      () => post('/auth/bind-student/', { student_id: studentId, name, college }),
      (res) => {
        setTokens({ access: res.data?.access || res.data?.token, refresh: res.data?.refresh })
        return { user: res.data?.user || null }
      },
    )
  },

  login({ username, password } = {}) {
    return asResult(
      () => post('/auth/token/', { username, password }, { auth: false }),
      (res) => {
        const token = res.data?.token || res.data?.access || ''
        if (!token) throw new ApiError('登录失败：服务端没有返回 token', { code: 'BAD_RESPONSE' })
        setTokens({ access: token, refresh: res.data?.refresh })
        return { token, user: res.data?.user || null }
      },
    )
  },

  register({ username, password, ...rest } = {}) {
    return asResult(
      () => post('/auth/register/', { username, password, ...rest }, { auth: false }),
      (res) => {
        // 有的后端注册完直接给 token，有的要再登一次，两种都兼容
        const token = res.data?.token || res.data?.access || ''
        if (token) setTokens({ access: token, refresh: res.data?.refresh })
        return { token, user: res.data?.user || null }
      },
    )
  },

  // 该来源 / 该标签 / 该价位组合下没有菜时后端回 404，对页面来说就是「没抽到」，返回 null 更顺手
  // category = 一级标签（美食/奶茶/甜点），tag = 二级标签（微辣/偏甜…，可空）
  // priceMin / priceMax = 价位区间（元，两端都含），可只传一头
  // exclude = 「最近摇到」里要一起避开的菜品 ID，都不是硬条件
  async pickRandom(
    source = 'all',
    { category = '', tag = '', priceMin = null, priceMax = null, exclude = [] } = {},
  ) {
    try {
      const params = { source }
      if (category) params.category = category
      if (tag) params.tag = tag
      if (typeof priceMin === 'number') params.price_min = priceMin
      if (typeof priceMax === 'number') params.price_max = priceMax
      const ids = Array.isArray(exclude) ? exclude.filter(Boolean) : []
      if (ids.length) params.exclude = ids.join(',')
      const res = await get('/dishes/random/', params)
      return res.data?.dish || res.data || null
    } catch (err) {
      if (err?.status === 404) return null
      throw err
    }
  },

  // 摇一摇的标签选项：level=1 一级（美食/奶茶/甜点），level=2 二级（可带 category 限定）
  async listDishTags({ level = '', category = '' } = {}) {
    const params = {}
    if (level) params.level = level
    if (category) params.category = category
    const res = await get('/dishes/tags/', params)
    return res.data?.items || []
  },

  async toggleLike(targetType, targetId) {
    const res = await post('/likes/toggle/', { target_type: targetType, target_id: targetId })
    return Boolean(res.data?.liked ?? res.data?.on ?? res.data)
  },

  async toggleFavorite(targetType, targetId) {
    const res = await post('/favorites/toggle/', { target_type: targetType, target_id: targetId })
    return Boolean(res.data?.favorited ?? res.data?.on ?? res.data)
  },

  async favoriteDishes() {
    // 只要菜品收藏：打卡收藏混进来会渲染成没有名字的空卡片
    const res = await get('/favorites/', { target_type: 'dish' })
    const list = res.data?.items || res.data
    return (Array.isArray(list) ? list : []).filter((d) => d && d.name)
  },

  addCheckin({ title, content, image, dishName, visibility } = {}) {
    return asResult(() =>
      post('/checkins/', { title, content, image, dish_name: dishName, visibility }),
    )
  },

  createVote({ title, target, targetCount } = {}) {
    return asResult(
      () => post('/votes/', { title, target, target_count: targetCount }),
      (res) => ({ vote: res.data?.vote || res.data || null }),
    )
  },

  castVote(voteId, option) {
    return asResult(() => post(`/votes/${encodeURIComponent(voteId)}/cast/`, { option }))
  },

  requestReview(voteId) {
    return asResult(
      () => post(`/votes/${encodeURIComponent(voteId)}/review/`),
      (res) => ({
        vote: res.data?.vote || null,
        targetCount: res.data?.targetCount ?? null,
      }),
    )
  },

  async deleteCheckin(id) {
    const res = await del(`/checkins/${encodeURIComponent(id)}/`)
    return res.data || { id }
  },

  async listCheckins(filter) {
    // 兼容三种用法：listCheckins()、listCheckins('mine')、listCheckins({ liked: 1 })
    let params = {}
    if (typeof filter === 'string') {
      if (filter === 'mine') params = { scope: 'mine' }
    } else if (filter && typeof filter === 'object') {
      params = { ...filter }
    }
    const res = await get('/checkins/', params)
    const list = res.data?.items || res.data
    return Array.isArray(list) ? list : []
  },

  async recognizeImage(image) {
    const res = await post('/recognize/', { image }, { timeout: 60000 })
    return {
      dishes: res.data?.dishes || [],
      note: res.data?.note || '',
      ready: res.data?.ready !== false,
    }
  },

  async loadPreferences() {
    const res = await get('/preferences/')
    return res.data || {}
  },

  async listVotes(filter) {
    // listVotes()、listVotes('mine')、listVotes({ mine: 1 }) 都支持
    let params = {}
    if (typeof filter === 'string') {
      if (filter === 'mine') params = { mine: 1 }
    } else if (filter && typeof filter === 'object') {
      params = { ...filter }
    }
    const res = await get('/votes/', params)
    const list = res.data?.items || res.data
    return Array.isArray(list) ? list : []
  },

  // 菜品列表（首页人气榜用）：先拿一页，再按热度排序
  async listDishes({ pageSize = 100 } = {}) {
    const res = await get('/dishes/', { page_size: pageSize })
    const items = res.data?.items || []
    return items.map((d) => ({ ...d, heat: d.heat ?? (d.likes || 0) + (d.favorites || 0) }))
  },

  // 单个菜品（详情页用，带 commentCount）
  async getDish(id) {
    const res = await get(`/dishes/${encodeURIComponent(id)}/`)
    return res.data?.dish || res.data || null
  },

  // 评论列表：免登录也能看
  async listDishComments(id, { page = 1, pageSize = 20 } = {}) {
    const res = await get(`/dishes/${encodeURIComponent(id)}/comments/`, {
      page,
      page_size: pageSize,
    })
    const items = res.data?.items || []
    return {
      items: Array.isArray(items) ? items : [],
      total: res.data?.total ?? (Array.isArray(items) ? items.length : 0),
    }
  },

  // 发评论：需登录；image 传 base64 data URL，不配图就留空
  addDishComment(id, { text = '', image = '' } = {}) {
    return asResult(
      () => post(`/dishes/${encodeURIComponent(id)}/comments/`, { text, image }),
      (res) => ({ comment: res.data?.comment || null, total: res.data?.total ?? null }),
    )
  },

  async logout() {
    clearTokens()
    return { ok: true, message: '已退出登录' }
  },

  report({ reportedId, targetType, targetId, reason } = {}) {    return asResult(
      () =>
        post('/reports/', {
          reported_id: reportedId,
          target_type: targetType,
          target_id: targetId,
          reason,
        }),
      (res) => ({
        reportCount: res.data?.reportCount ?? 0,
        autoMuted: Boolean(res.data?.autoMuted),
      }),
    )
  },
}

// ---------------------------------------------------------------------------
// 对外导出：页面只依赖这些函数名，换实现不影响调用方
// ---------------------------------------------------------------------------

const impl = http

export const verifyStudent = (params) => impl.verifyStudent(params)
export const login = (params) => impl.login(params)
export const register = (params) => impl.register(params)
export const pickRandom = (source, params) => impl.pickRandom(source, params)
export const listDishTags = (params) => impl.listDishTags(params)
export const toggleLike = (targetType, targetId) => impl.toggleLike(targetType, targetId)
export const toggleFavorite = (targetType, targetId) => impl.toggleFavorite(targetType, targetId)
export const favoriteDishes = () => impl.favoriteDishes()
export const addCheckin = (params) => impl.addCheckin(params)
export const createVote = (params) => impl.createVote(params)
export const castVote = (voteId, option) => impl.castVote(voteId, option)
export const requestReview = (voteId) => impl.requestReview(voteId)
export const listCheckins = (scope) => impl.listCheckins(scope)
export const deleteCheckin = (id) => impl.deleteCheckin(id)
export const recognizeImage = (image) => impl.recognizeImage(image)
export const loadPreferences = () => impl.loadPreferences()
export const listVotes = (filter) => impl.listVotes(filter)
export const listDishes = (params) => impl.listDishes(params)
export const getDish = (id) => impl.getDish(id)
export const listDishComments = (id, params) => impl.listDishComments(id, params)
export const addDishComment = (id, params) => impl.addDishComment(id, params)
export const logout = () => impl.logout()
export const report = (params) => impl.report(params)

// 页面想主动处理错误（比如 401 跳登录）时用得上
export { ApiError, messageOf }
