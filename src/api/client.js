import { ERROR_MESSAGES, codeOfStatus } from './errors'

/**
 * 契约层 HTTP 客户端：只用原生 fetch，不引第三方库。
 * 负责 baseURL 拼接、JSON 序列化、超时、Bearer 鉴权，并把后端统一的
 * { ok, data, message, code } 解析成信封返回；任何失败都抛 ApiError，
 * 页面只需要 catch 一种错误。
 */

const TOKEN_KEY = 'what2eat:token'
const REFRESH_KEY = 'what2eat:refresh'
// 免费托管（Render Free）会休眠，首个请求要等实例冷启动，10s 容易直接超时
const DEFAULT_TIMEOUT = 20 * 1000

// 取一层 env 兜底：正常在 Vite 里跑一定有值，脱离 Vite（比如单测）时也不会在 import 阶段炸掉
const env = import.meta.env || {}

/** 后端地址；优先级：构建变量 → 本机后端 → 线上后端 */
const PROD_API_FALLBACK = 'https://what2eat-api-production.up.railway.app/api'
const DEV_API_FALLBACK = 'http://127.0.0.1:8000/api'

const isLocalHost = () => {
  const host = typeof location !== 'undefined' ? location.hostname : ''
  return !host || host === 'localhost' || host === '127.0.0.1'
}

function resolveBaseUrl() {
  const raw = String(env.VITE_API_BASE || '').trim().replace(/\/+$/, '')

  // 相对地址（"/api"）在静态托管上等于打自己：Pages / Netlify 会把未知路径
  // 回退成 index.html，于是拿到 HTML 而不是接口数据。宁可改用兜底地址。
  if (raw && raw.startsWith('/')) {
    console.warn(
      `[api] VITE_API_BASE 配成了相对地址“${raw}”，会请求到前端自己身上。` +
        '已忽略，改用兜底地址。',
    )
  } else if (raw) {
    return raw
  }

  // 没配（或配了相对地址）时按环境给个合理默认值，别让整站直接不可用：
  // 本机开发 → 打本地 Django；公网部署（漏配变量很常见）→ 打线上后端
  const fallback = isLocalHost() ? DEV_API_FALLBACK : PROD_API_FALLBACK
  console.warn(
    `[api] 没有可用的 VITE_API_BASE，已自动使用 ${fallback}。` +
      '要改地址请设置这个环境变量后重新构建。',
  )
  return fallback
}

// 用 let：运行时如果发现请求打到了静态托管，可以自动切到兜底地址再试一次
let BASE_URL = resolveBaseUrl()

/** 发现地址明显不对时，切到公网后端（只切一次，避免来回弹跳） */
function switchToFallback() {
  if (BASE_URL === PROD_API_FALLBACK || isLocalHost()) return false
  console.warn(`[api] 请求打到了前端域名，自动改连 ${PROD_API_FALLBACK}`)
  BASE_URL = PROD_API_FALLBACK
  return true
}

/** 统一错误类型：status / code / message 三件套，够页面做提示和分支了 */
export class ApiError extends Error {
  /**
   * @param {string} message 给人看的中文提示
   * @param {{ status?: number, code?: string, data?: any }} [extra]
   *   status = 0 表示请求没发出去（断网 / 超时）
   */
  constructor(message, extra = {}) {
    super(message || ERROR_MESSAGES.UNKNOWN)
    this.name = 'ApiError'
    this.status = extra.status || 0
    // 没给业务码就按状态码推一个，别让 UNKNOWN 把 401/500 的提示盖掉
    this.code = extra.code || codeOfStatus(this.status)
    this.data = extra.data ?? null
  }
}

const isApiError = (err) => err instanceof ApiError || err?.name === 'ApiError'

// ---------------------------------------------------------------------------
// token：存在 localStorage，刷新页面不掉登录态
// ---------------------------------------------------------------------------

function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || ''
  } catch {
    return ''
  }
}

/** 传空值等于清空，方便登录失效时统一处理 */
export function setToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* 无痕模式下写不进去，当次会话仍然可用 */
  }
}

export function clearToken() {
  setToken('')
}

/** refresh token 单独存一份，access 过期时用它换新的 */
function getRefreshToken() {
  try {
    return localStorage.getItem(REFRESH_KEY) || ''
  } catch {
    return ''
  }
}

export function setRefreshToken(token) {
  try {
    if (token) localStorage.setItem(REFRESH_KEY, token)
    else localStorage.removeItem(REFRESH_KEY)
  } catch {
    /* 无痕模式写不进去 */
  }
}

/** 一次登录会同时拿到 access + refresh，这里统一存 */
export function setTokens({ access, refresh } = {}) {
  if (access) setToken(access)
  if (refresh) setRefreshToken(refresh)
}

export function clearTokens() {
  clearToken()
  setRefreshToken('')
}

export const hasRefreshToken = () => Boolean(getRefreshToken())

// ---------------------------------------------------------------------------
// 请求
// ---------------------------------------------------------------------------

function buildUrl(path, params) {
  const p = String(path || '')
  let url = /^https?:\/\//i.test(p) ? p : `${BASE_URL}${p.startsWith('/') ? '' : '/'}${p}`

  const search = new URLSearchParams()
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') search.append(key, value)
  })
  const qs = search.toString()
  if (qs) url += (url.includes('?') ? '&' : '?') + qs
  return url
}

/** 后端可能返回裸数据（比如代理层塞的 JSON），这里统一成信封 */
function normalize(payload, status) {
  if (payload && typeof payload === 'object' && typeof payload.ok === 'boolean') {
    return {
      ok: payload.ok,
      data: payload.data ?? null,
      message: payload.message || '',
      code: payload.code ?? null,
    }
  }
  return { ok: status >= 200 && status < 300, data: payload ?? null, message: '', code: null }
}

/**
 * 发一个请求，成功 resolve 信封 { ok, data, message, code }，失败 reject ApiError。
 * @param {string} path 相对 BASE_URL 的路径，如 '/votes/1/cast/'
 * @param {{ method?: string, body?: any, params?: object, headers?: object, timeout?: number, auth?: boolean }} [options]
 */
async function rawRequest(path, options = {}) {
  const { method = 'GET', body, params, headers, timeout = DEFAULT_TIMEOUT, auth = true } = options

  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)

  const finalHeaders = { Accept: 'application/json', ...(headers || {}) }
  const init = { method, headers: finalHeaders, signal: controller.signal }

  if (body !== undefined) {
    finalHeaders['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }

  const token = auth ? getToken() : ''
  if (token) finalHeaders.Authorization = `Bearer ${token}`

  try {
    const res = await fetch(buildUrl(path, params), init)
    const text = await res.text().catch(() => '')

    let payload = null
    if (text) {
      try {
        payload = JSON.parse(text)
      } catch {
        // 期望 JSON 却拿到 HTML，两种情况要分开报，不然会误导排查方向：
        // 1) 请求打到了前端自己的域名 → 构建时没配 VITE_API_BASE
        // 2) 请求确实到了后端，但那个接口不存在（旧版本）→ 后端没部署最新代码
        const pageHost = typeof location !== 'undefined' ? location.host : ''
        let sameHost = false
        try {
          sameHost = new URL(buildUrl(path, params), pageHost ? `http://${pageHost}` : undefined).host === pageHost
        } catch {
          sameHost = false
        }

        if (sameHost) {
          console.error(
            `[api] ${method} ${path} 返回 ${res.status} 但不是 JSON（拿到了 HTML）。` +
              '说明请求打到了前端自己的域名，构建时没有配置 VITE_API_BASE',
          )
          throw new ApiError(
            '接口返回的是网页而不是数据：前端没有配置后端地址（VITE_API_BASE）',
            { status: res.status, code: 'NO_API_BASE' },
          )
        }

        console.error(
          `[api] ${method} ${path} 返回 ${res.status}，后端返回了网页而不是数据。` +
            '通常说明这个接口在后端还不存在（后端版本比前端旧）',
        )
        throw new ApiError(
          res.status === 404
            ? '这个功能的后端还没更新，需要重新部署后端'
            : `后端返回了网页（HTTP ${res.status}），多半是接口不存在，请重新部署后端`,
          { status: res.status, code: 'BACKEND_HTML' },
        )
      }
    } else if ((res.status === 404 || res.status === 405) && !text) {
      // 静态托管（Netlify / Pages）收到 POST 会回 405，说明构建时没配 VITE_API_BASE，
      // 请求打到了前端自己身上。
      console.error(
        `[api] ${method} ${path} 返回 ${res.status}：请求打到了前端自己的域名。` +
          '构建时没有配置 VITE_API_BASE（见 netlify.toml / .env.example）',
      )
      throw new ApiError(
        '前端没有配置后端地址（VITE_API_BASE），请求发到了页面自己身上',
        { status: res.status, code: 'NO_API_BASE' },
      )
    } else if (res.status >= 200 && res.status < 300) {
      // 2xx 却没有响应体：多半是连接被中途截断（dev server 的 broken pipe），
      // 不能当成成功，否则页面会拿着空数据继续跑。
      console.error(`[api] ${method} ${path} 返回 ${res.status} 但响应体为空`)
      throw new ApiError(
        '服务器返回了空响应，连接可能被中断了，请再试一次',
        { status: res.status, code: 'EMPTY_RESPONSE' },
      )
    }

    const env = normalize(payload, res.status)

    // 状态码和业务 ok 任一说失败就算失败，宁可多报错也不要假装成功
    if (!res.ok || !env.ok) {
      const code = env.code || codeOfStatus(res.status)
      if (code === 'UNKNOWN' || !env.message) {
        console.error(`[api] ${method} ${path} 失败 status=${res.status}`, payload)
      }
      throw new ApiError(env.message || ERROR_MESSAGES[code] || ERROR_MESSAGES.UNKNOWN, {
        status: res.status,
        code,
        data: env.data,
      })
    }

    return env
  } catch (err) {
    if (isApiError(err)) throw err
    if (err?.name === 'AbortError') throw new ApiError(ERROR_MESSAGES.TIMEOUT, { code: 'TIMEOUT' })
    throw new ApiError(ERROR_MESSAGES.NETWORK, { code: 'NETWORK' })
  } finally {
    clearTimeout(timer)
  }
}

// ---------------------------------------------------------------------------
// access 过期自动续期
// ---------------------------------------------------------------------------

let refreshing = null // 单飞：并发的多个 401 只发一次刷新请求

/**
 * 用 refresh token 换新的 access。
 * @returns {Promise<boolean>} 是否换到了新 token
 */
function refreshAccessToken() {
  if (refreshing) return refreshing

  const refresh = getRefreshToken()
  if (!refresh) return Promise.resolve(false)

  refreshing = (async () => {
    try {
      const res = await fetch(buildUrl('/auth/token/refresh/'), {
        method: 'POST',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh }),
      })
      const data = await res.json().catch(() => null)
      const payload = data?.data || data || {}
      const access = payload.access || payload.token
      if (!res.ok || !access) {
        clearTokens()
        return false
      }
      setToken(access)
      if (payload.refresh) setRefreshToken(payload.refresh)
      return true
    } catch {
      // 网络问题不当作「登录失效」，保留 token 等下次再试
      return false
    } finally {
      refreshing = null
    }
  })()

  return refreshing
}

/**
 * 对外统一的请求入口：遇到 401 先尝试用 refresh token 续期，成功后把原请求重放一次。
 * 续期失败才真正清登录态。
 */
async function request(path, options = {}) {
  try {
    return await rawRequest(path, options)
  } catch (err) {
    // 请求打到了前端自己的域名（返回 HTML / 405）：切到兜底地址重试一次
    if (isApiError(err) && err.code === 'NO_API_BASE' && switchToFallback()) {
      return rawRequest(path, options)
    }

    const shouldRefresh =
      isApiError(err) && err.status === 401 && options.auth !== false && hasRefreshToken()
    if (!shouldRefresh) {
      if (isApiError(err) && err.status === 401) clearTokens()
      throw err
    }

    const ok = await refreshAccessToken()
    if (!ok) {
      clearTokens()
      throw err
    }

    // 用新 access 重放一次；再 401 就直接抛（不会无限递归）
    try {
      return await rawRequest(path, options)
    } catch (retryErr) {
      if (isApiError(retryErr) && retryErr.status === 401) clearTokens()
      throw retryErr
    }
  }
}

/**
 * 预热：真接口模式下页面一打开就悄悄打一次 /health/。
 * 免费托管 15 分钟无流量会休眠，冷启动约 30 秒——提前叫醒，
 * 等用户真正点「抽一道」时实例已经起来了。
 */
export function warmup() {
  if (typeof fetch !== 'function') return
  try {
    fetch(buildUrl('/health/'), { method: 'GET', cache: 'no-store' }).catch(() => {})
  } catch {
    /* 预热失败无所谓，正式请求会给出提示 */
  }
}

/** GET 快捷方式，params 里空值会被自动丢掉 */
export const get = (path, params, options = {}) => request(path, { ...options, method: 'GET', params })

/** DELETE 快捷方式 */
export const del = (path, options = {}) => request(path, { ...options, method: 'DELETE' })

/** POST 快捷方式，body 自动 JSON 序列化 */
export const post = (path, body, options = {}) => request(path, { ...options, method: 'POST', body })
