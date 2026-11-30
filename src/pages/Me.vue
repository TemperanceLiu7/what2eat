<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { listCheckins, listDishes, toggleFavorite, toggleLike } from '@/api'
import {
  bindStudent,
  isLoggedIn,
  isMuted,
  isVerified,
  loadCheckins,
  loadFavorites,
  loadVotes,
  logout,
  mutedUntilText,
  ui,
  setEatenAvoid,
} from '@/stores/app'
import { toast } from '@/composables/useToast'
import { fmtTime } from '@/utils/format'
import UField from '@/ui/UField.vue'
import UButton from '@/ui/UButton.vue'
import ThemeSwitcher from '@/ui/ThemeSwitcher.vue'

const router = useRouter()

// 「点赞」这一格统计的是「我赞过的打卡」，需要单独查一次
const likedCheckins = ref([])
const likedDishes = ref([])
const favCheckinCount = ref(0)
const favCheckins = ref([])

/** 打卡收藏：既算进「收藏」数字，也在收藏区列出来 */
async function loadFavCheckins() {
  if (!isLoggedIn.value) {
    favCheckinCount.value = 0
    favCheckins.value = []
    return
  }
  try {
    const list = await listCheckins({ favorited: 1 })
    favCheckins.value = list
    favCheckinCount.value = list.length
  } catch {
    favCheckinCount.value = 0
    favCheckins.value = []
  }
}

/** 点赞的菜品：/dishes/ 会给每个菜带 liked 标记 */
async function loadLikedDishes() {
  if (!isLoggedIn.value) {
    likedDishes.value = []
    return
  }
  try {
    const list = await listDishes({ pageSize: 100 })
    likedDishes.value = list.filter((d) => d.liked)
  } catch {
    likedDishes.value = []
  }
}

/** 取消点赞：菜品 / 打卡两种 */
async function unlikeDish(d) {
  try {
    await toggleLike('dish', d.id)
    await loadLikedDishes()
    toast('已取消点赞')
  } catch (err) {
    toast(err?.message || '操作失败')
  }
}

async function unlikeCheckin(c) {
  try {
    await toggleLike('checkin', c.id)
    await loadLikedCheckins()
    toast('已取消点赞')
  } catch (err) {
    toast(err?.message || '操作失败')
  }
}

/** 取消收藏：打卡 / 菜品两种 */
async function unfavCheckin(c) {
  try {
    await toggleFavorite('checkin', c.id)
    await loadFavCheckins()
    toast('已取消收藏')
  } catch (err) {
    toast(err?.message || '操作失败')
  }
}

/** 点赞的打卡 */
async function loadLikedCheckins() {
  if (!isLoggedIn.value) {
    likedCheckins.value = []
    return
  }
  try {
    likedCheckins.value = await listCheckins({ liked: 1 })
  } catch {
    likedCheckins.value = []
  }
}

const sid = ref('')
const name = ref('')
const college = ref('')

// 每格都能点：跳到对应的列表去看详情
// 四个数字都是「我的」，没登录时一律显示 0——
// 否则会把别处加载的公开列表（广场）当成自己的数据。
const stats = computed(() => {
  if (!isLoggedIn.value) {
    return [
      { label: '打卡', value: 0 },
      { label: '收藏', value: 0 },
      { label: '点赞', value: 0 },
      { label: '投票', value: 0 },
    ]
  }
  return [
    { label: '打卡', value: ui.checkins.length, to: '/checkin?scope=mine' },
    { label: '收藏', value: favs.value.length + favCheckinCount.value, anchor: '#favorites' },
    { label: '点赞', value: likedDishes.value.length + likedCheckins.value.length, anchor: '#likes' },
    { label: '投票', value: myVotes.value.length, to: '/vote' },
  ]
})

// 收藏在本页，滚过去就行；其余跳到对应页面
function goStat(s) {
  if (s.anchor) {
    const el = document.querySelector(s.anchor)
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    return
  }
  if (s.to) router.push(s.to)
}

const favs = computed(() => ui.favoriteList || [])

const recent = computed(() => ui.eaten.slice(0, 5))

/** 只看自己发起的投票：旧后端会忽略 mine 参数，这里按 creator.id 兜底过滤 */
const myVotes = computed(() => {
  const me = String(ui.user?.id ?? '')
  if (!me) return []
  return (ui.votes || []).filter((v) => {
    const cid = v.creator?.id
    return cid == null ? true : String(cid) === me
  })
})

const passing = computed(() => myVotes.value.filter((v) => v.status === 'passed').length)

async function refreshAll() {
  if (!isLoggedIn.value) return
  await Promise.allSettled([loadCheckins('mine'), loadVotes('mine'), loadFavorites()])
}

onMounted(async () => {
  await refreshAll()
  await loadLikedCheckins()
  await loadLikedDishes()
  await loadFavCheckins()
})

function toggleAvoid(d) {
  const nowAvoid = d.avoid !== false
  setEatenAvoid(d.dishId ?? d.id, !nowAvoid)
  toast(nowAvoid ? `「${d.name}」不再避开，还会抽到` : `「${d.name}」重新加入避开`)
}

async function doVerify() {
  if (!isLoggedIn.value) {
    toast('请先登录')
    router.push({ path: '/login', query: { redirect: '/me' } })
    return
  }
  const res = await bindStudent({
    studentId: sid.value.trim(),
    name: name.value.trim(),
    college: college.value.trim(),
  })
  toast(res.message)
  if (res.ok) await refreshAll()
}

async function unfav(id) {
  try {
    await toggleFavorite('dish', id)
    toast('已取消收藏')
    await loadFavorites()
  } catch (err) {
    toast(err?.message || '操作失败')
  }
}

async function doLogout() {
  await logout()
  toast('已退出登录')
  router.replace('/login')
}
</script>

<template>
  <div class="page me">
    <h1 class="me-title">我的</h1>

    <!-- 收藏 -->
    <section id="favorites" class="block">
      <div class="section-head">
        <h2>我的收藏</h2>
        <span class="sub">{{ favs.length + favCheckins.length }} 个</span>
      </div>

      <div v-if="!favs.length && !favCheckins.length" class="card empty">
        还没有收藏的菜品哦
      </div>

      <template v-else>
        <p v-if="favs.length" class="fav-sub">收藏的菜品</p>
        <div class="fav-list">
          <div v-for="d in favs" :key="d.id" class="card fav-item">
            <span class="fav-emoji">{{ d.emoji }}</span>
            <div class="fav-body">
              <p class="fav-name">{{ d.name }}</p>
              <p class="muted">{{ d.shop?.name }} · ¥{{ d.price }}</p>
            </div>
            <button class="fav-remove" @click="unfav(d.id)">取消</button>
          </div>
        </div>

        <!-- 收藏的打卡 -->
        <div v-if="favCheckins.length" class="fav-checkins">
          <p class="fav-sub">收藏的打卡</p>
          <div v-for="c in favCheckins" :key="c.id" class="card fav-checkin">
            <img v-if="c.image" :src="c.image" class="fci-thumb" alt="" />
            <div class="fav-body">
              <p class="fav-name">{{ c.title || c.dishName || c.content || '打卡' }}</p>
              <p class="muted">@{{ c.user?.username || c.who }} · {{ fmtTime(c.at) }}</p>
            </div>
            <button class="fav-remove" @click="unfavCheckin(c)">取消</button>
          </div>
        </div>
      </template>
    </section>

    <!-- 点赞 -->
    <section id="likes" class="block">
      <div class="section-head">
        <h2>我的点赞</h2>
        <span class="sub">{{ likedDishes.length + likedCheckins.length }} 个</span>
      </div>

      <div v-if="!likedDishes.length && !likedCheckins.length" class="card empty">
        还没有点赞的菜品哦
      </div>

      <template v-else>
        <p v-if="likedDishes.length" class="fav-sub">点赞的菜品</p>
        <div class="fav-list">
          <div v-for="d in likedDishes" :key="d.id" class="card fav-item">
            <span class="fav-emoji">{{ d.emoji }}</span>
            <div class="fav-body">
              <p class="fav-name">{{ d.name }}</p>
              <p class="muted">{{ d.shop?.name }} · ¥{{ d.price }}</p>
            </div>
            <button class="fav-remove" @click="unlikeDish(d)">取消</button>
          </div>
        </div>

        <div v-if="likedCheckins.length" class="fav-checkins">
          <p class="fav-sub">点赞的打卡</p>
          <div v-for="c in likedCheckins" :key="c.id" class="card fav-checkin">
            <img v-if="c.image" :src="c.image" class="fci-thumb" alt="" />
            <div class="fav-body">
              <p class="fav-name">{{ c.title || c.dishName || c.content || '打卡' }}</p>
              <p class="muted">@{{ c.user?.username || c.who }} · {{ fmtTime(c.at) }}</p>
            </div>
            <button class="fav-remove" @click="unlikeCheckin(c)">取消</button>
          </div>
        </div>
      </template>
    </section>

    <!-- 数据统计 -->
    <section class="stats">
      <button
        v-for="s in stats"
        :key="s.label"
        class="stat"
        :class="{ clickable: s.to || s.anchor }"
        @click="goStat(s)"
      >
        <span class="stat-value">{{ s.value }}</span>
        <span class="stat-label">{{ s.label }}</span>
      </button>
    </section>

    <p v-if="myVotes.length" class="muted pass-tip">
      已发起 {{ myVotes.length }} 个投票，其中 {{ passing }} 个达到「过半同意」。
    </p>

    <!-- 最近摇到 -->
    <section v-if="recent.length" class="block">
      <div class="section-head">
        <h2>最近摇到</h2>
        <span class="sub">随机推荐会自动避开这些</span>
      </div>
      <ul class="recent-list card">
        <li v-for="d in recent" :key="d.id">
          <span class="r-emoji">{{ d.emoji }}</span>
          <span class="r-name">{{ d.name }}</span>
          <span class="muted">{{ d.shop?.name }}</span>
          <button
            class="avoid-btn"
            :class="{ off: d.avoid === false }"
            @click="toggleAvoid(d)"
          >
            {{ d.avoid === false ? '恢复避开' : '不再避开' }}
          </button>
        </li>
      </ul>
    </section>

    <!-- 身份验证 -->
    <section v-if="!isLoggedIn" class="card verify">
      <div class="section-head">
        <h2>还没有登录</h2>
      </div>
      <p class="muted">
        随机推荐不需要登录；<br />
        发布打卡、发起投票、点赞收藏需要登录并完成学号核验。
      </p>
      <UButton type="primary" block @click="router.push({ path: '/login', query: { redirect: '/me' } })">
        去登录 / 注册
      </UButton>
    </section>

    <section v-else-if="!isVerified" class="card verify">
      <div class="section-head">
        <h2>学生身份核验</h2>
      </div>
      <p class="muted">
        学号、姓名、学院三项与学籍数据一致才能绑定成功。
      </p>

      <div class="verify-form">
        <UField v-model="sid" placeholder="学号" />
        <UField v-model="name" placeholder="姓名" />
        <UField v-model="college" placeholder="学院" />
        <UButton type="primary" block @click="doVerify">提交核验</UButton>
      </div>
    </section>

    <section v-else class="card verified-card">
      <div class="v-row">
        <span class="v-badge">已认证</span>
      </div>
      <p class="v-name">{{ ui.user?.name }} · {{ ui.user?.college }}</p>
      <p v-if="isMuted" class="muted-warn">
        注意：账号已被{{ ui.user?.banned ? '封禁' : '禁言' }}<span v-if="mutedUntilText">，解禁时间 {{ mutedUntilText }}</span>
        ，期间无法发布内容。
      </p>
      <p v-else-if="ui.user?.reportCount" class="muted-warn soft">
        累计被举报 {{ ui.user.reportCount }} 次，请注意发布内容。
      </p>
      <p class="v-id">学号 {{ ui.user?.studentId }}</p>
    </section>

    <!-- 界面主题 -->
    <section class="card theme-card">
      <div class="section-head">
        <h2>界面主题</h2>
      </div>
      <ThemeSwitcher />
    </section>

    <section class="block">
      <button v-if="isLoggedIn" class="reset" @click="doLogout">退出登录</button>
    </section>
  </div>
</template>

<style scoped>
/* 用 flex + gap 统一各区块间距，避免「有的靠 margin-top、有的靠 margin-bottom」互相顶不上 */
.page.me {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.me-title {
  font-size: 28px;
  margin-bottom: 0;
}

.theme-card {
  margin-bottom: 0;
}

.theme-card :deep(.theme-switcher) {
  margin-top: 10px;
}

.verify {
  margin-bottom: 0;
}

.verify p {
  margin-bottom: 14px;
}

.verify-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-width: 420px;
}

.verified-card {
  margin-bottom: 0;
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 2px solid var(--brand-2);
}

.v-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.v-badge {
  font-size: 15px;
  font-weight: 700;
  color: var(--brand-2-deep);
}

.v-id {
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

.v-name {
  font-size: 14px;
  margin-bottom: 8px;
}

.muted-warn {
  font-size: 13px;
  line-height: 1.6;
  color: var(--brand);
  background: var(--brand-soft);
  border-radius: var(--radius-md);
  padding: 8px 10px;
  margin-bottom: 10px;
}

.muted-warn.soft {
  color: var(--brand-2-deep);
  background: var(--surface-soft);
}

.stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.stat {
  background: #fff;
  border: none;
  font-family: inherit;
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-sm);
  padding: 14px 10px;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 2px;
  transition: transform 0.15s, box-shadow 0.15s;
}

.stat.clickable {
  cursor: pointer;
}

.stat.clickable:hover {
  transform: translateY(-2px);
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.08);
}

.stat-emoji {
  font-size: 16px;
}

.stat-value {
  font-size: 20px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.stat-label {
  font-size: 12px;
  color: var(--muted);
}

.pass-tip {
  margin: 0;
}

.block {
  margin-top: 0;
}

.fav-sub {
  margin: 14px 0 8px;
  font-size: 12px;
  color: var(--muted);
}

.fav-checkin {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px;
  margin-bottom: 10px;
}

.fci-thumb {
  width: 52px;
  height: 52px;
  border-radius: var(--radius-md);
  object-fit: cover;
  flex-shrink: 0;
}

/* 滚动到 #favorites 时给吸顶导航留出空间 */
#favorites,
#likes {
  scroll-margin-top: 72px;
}

.fav-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.fav-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px;
}

.fav-emoji {
  font-size: 24px;
}

.fav-body {
  flex: 1;
  min-width: 0;
}

.fav-name {
  font-size: 14px;
  font-weight: 600;
  margin-bottom: 2px;
}

.fav-remove {
  border: 1px solid var(--line);
  background: #fff;
  border-radius: var(--radius-md);
  padding: 5px 10px;
  font-size: 12px;
  color: var(--muted);
  flex-shrink: 0;
}

.fav-remove:hover {
  color: var(--brand);
  border-color: var(--brand-line);
}

.avoid-btn {
  margin-left: auto;
  border: 1px solid var(--line);
  background: transparent;
  color: var(--muted);
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s;
  flex-shrink: 0;
}

.avoid-btn:hover {
  color: var(--brand);
  border-color: var(--brand);
}

.avoid-btn.off {
  color: var(--brand);
  border-color: var(--brand);
}

.recent-list {
  list-style: none;
  padding: 6px 18px;
}

.recent-list li {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 0;
  border-bottom: 1px dashed var(--line);
  font-size: 14px;
}

.recent-list li:last-child {
  border-bottom: none;
}

.r-emoji {
  font-size: 16px;
}

.r-name {
  flex: 1;
}

.reset {
  width: 100%;
  padding: 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--line);
  background: #fff;
  color: var(--muted);
  font-size: 13px;
}

.reset:hover {
  color: var(--brand);
  border-color: var(--brand-line);
}

@media (max-width: 820px) {
  .me-title {
    font-size: 22px;
    margin-bottom: 14px;
  }
  .stats {
    gap: 8px;
  }
  .fav-list {
    grid-template-columns: 1fr;
  }
  .verify-form {
    max-width: none;
  }
}
</style>
