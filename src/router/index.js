import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  { path: '/', redirect: '/personal' },
  { path: '/draw', name: 'home', component: () => import('@/pages/Home.vue'), meta: { title: '随机推荐' } },
  { path: '/dish/:id', name: 'dish', component: () => import('@/pages/DishDetail.vue'), meta: { title: '菜品详情' } },
  { path: '/checkin', name: 'checkin', component: () => import('@/pages/Checkin.vue'), meta: { title: '备餐打卡' } },
  { path: '/vote', name: 'vote', component: () => import('@/pages/Vote.vue'), meta: { title: '吃不吃投票' } },
  { path: '/personal', name: 'personal', component: () => import('@/pages/Personal.vue'), meta: { title: '个人' } },
  { path: '/community', name: 'community', component: () => import('@/pages/Community.vue'), meta: { title: '社区' } },
  { path: '/eat', name: 'eat', component: () => import('@/pages/Eat.vue'), meta: { title: '今天吃了啥' } },
  { path: '/me', name: 'me', component: () => import('@/pages/Me.vue'), meta: { title: '我的' } },
  { path: '/login', name: 'login', component: () => import('@/pages/Login.vue'), meta: { title: '登录' } },
  { path: '/:pathMatch(.*)*', redirect: '/personal' },
]

const router = createRouter({
  // 部署在根路径，BASE_URL 就是 '/'；用这个变量是为了以后换路径不用改代码
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} · 今天吃什么` : '今天吃什么 · 校园随机推荐'
  // 正常跳转成功，清掉「已经自动刷过一次」的标记
  try {
    sessionStorage.removeItem('what2eat:chunk-reload')
  } catch {
    /* 隐私模式下 sessionStorage 可能不可用 */
  }
})

/**
 * 站点重新部署后，旧页面里引用的 chunk 文件名已经不存在，
 * 点懒加载路由会报 "Failed to fetch dynamically imported module"，表现为「点了没反应」。
 * 这里捕获一次并强制刷新，用户就能拿到新版本。
 */
router.onError((err, to) => {
  const msg = String(err?.message || '')
  const isChunkError = /dynamically imported module|Importing a module script failed|Loading chunk/i.test(msg)
  if (!isChunkError) return

  console.error('[router] chunk 加载失败，可能是站点刚更新过', msg, '目标：', to?.fullPath)
  try {
    if (sessionStorage.getItem('what2eat:chunk-reload')) return
    sessionStorage.setItem('what2eat:chunk-reload', '1')
  } catch {
    /* 拿不到 sessionStorage 就直接刷，最多刷一次是因为下面这个 reload 会带回内存态 */
  }
  window.location.assign(to?.fullPath || '/')
})

export default router
