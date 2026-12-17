<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { PERSONAL_SOURCES, SOURCES } from '@/constants/sources'
import { listDishTags, listDishes, pickRandom, toggleFavorite, toggleLike } from '@/api'
import { eatenDishIds, isLoggedIn, pushEaten, ui } from '@/stores/app'
import { toast } from '@/composables/useToast'
import { useIsMobile } from '@/composables/useIsMobile'
import UButton from '@/ui/UButton.vue'

const router = useRouter()
const isMobile = useIsMobile()

const source = ref('all')
const dish = ref(null)
const rolling = ref(false)
// 抽签序号：让「同一道菜再次中签」也能重播入场动画（key 里带上它）
const drawSeq = ref(0)

// 标签分两级：一级（美食/奶茶/甜点，每道菜必有一个）先选；
// 二级（微辣/偏甜/热乎的…，可以没有）只在一级选了「美食」时出现，选了就硬过滤。
const GROUP_KEY = 'what2eat:drawGroup'
const TAG_KEY = 'what2eat:drawTag'
const PRICE_KEY = 'what2eat:drawPrice'
const GROUP_ICON = { 美食: '🍚', 奶茶: '🥤', 甜点: '🍰' }

// 价位档：两端都含（10 元的菜在「0-10」和「10-20」里都算），最后一档只给下限
const PRICE_RANGES = [
  { key: '0-10', label: '0–10 元', min: 0, max: 10 },
  { key: '10-20', label: '10–20 元', min: 10, max: 20 },
  { key: '20-30', label: '20–30 元', min: 20, max: 30 },
  { key: '30+', label: '30 元以上', min: 30, max: null },
]

function readStore(key) {
  try {
    return localStorage.getItem(key) || ''
  } catch {
    return ''
  }
}

function writeStore(key, value) {
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
  } catch {
    /* 无痕模式下写不进去，不影响本次使用 */
  }
}

const group = ref(readStore(GROUP_KEY))
const groups = ref([])
const tag = ref(readStore(TAG_KEY))
const tags = ref([])
// 价位：空字符串表示不限
const priceKey = ref(readStore(PRICE_KEY))
const priceRange = computed(() => PRICE_RANGES.find((p) => p.key === priceKey.value) || null)

/** 换范围 / 换标签时清掉上一道，免得旧结果还挂在「只要微辣」下面 */
function clearResult() {
  dish.value = null
  liked.value = false
  faved.value = false
}

function selectSource(key) {
  if (source.value === key) return
  // 「我想吃 / 吃过」是跟账号绑定的，没登录先去登录
  if (PERSONAL_SOURCES.includes(key) && !isLoggedIn.value) {
    const label = SOURCES.find((s) => s.key === key)?.label || ''
    toast(`登录后才能按「${label}」抽签`)
    router.push('/login')
    return
  }
  source.value = key
  clearResult()
}

/** 二级标签随一级变：奶茶/甜点下没有二级标签，框就不渲染 */
async function loadSubTags() {
  if (!group.value) {
    tags.value = []
    return
  }
  tags.value = await listDishTags({ level: 2, category: group.value })
  if (tag.value && !tags.value.some((t) => t.name === tag.value)) {
    tag.value = ''
    writeStore(TAG_KEY, '')
  }
}

async function selectGroup(name) {
  if (group.value === name) return
  group.value = name
  writeStore(GROUP_KEY, name)
  tag.value = ''
  writeStore(TAG_KEY, '')
  clearResult()
  try {
    await loadSubTags()
  } catch {
    tags.value = []
  }
}

function pickTag(name) {
  if (tag.value === name) return
  tag.value = name
  writeStore(TAG_KEY, name)
  clearResult()
}

/** 换价位：空字符串 = 不限 */
function pickPrice(key) {
  if (priceKey.value === key) return
  priceKey.value = key
  writeStore(PRICE_KEY, key)
  clearResult()
}

// 各主题横幅贴纸（右上角 / 左下角）与抽签彩带配色
const STICKERS = {
  latte: { top: '☕\uFE0F', bottom: '🍰' },
  lemon: { top: '🍋', bottom: '🥤' },
  peach: { top: '🍑', bottom: '🍨' },
}
const CONFETTI_COLORS = {
  latte: ['#b5673f', '#e9b44c', '#f4edd9', '#8a5a44', '#7d9168', '#e8913f'],
  lemon: ['#6faecf', '#efc65e', '#fdfaf0', '#5796b6', '#7fb8d6', '#a6d0e6'],
  peach: ['#e08280', '#fbdca5', '#fff3f3', '#c96664', '#f69e9d', '#f8c3cb'],
}
const stickerTop = computed(() => STICKERS[ui.theme]?.top || STICKERS.latte.top)
const stickerBottom = computed(() => STICKERS[ui.theme]?.bottom || STICKERS.latte.bottom)

const confetti = ref([])
let confettiSeq = 0
function burstConfetti() {
  const colors = CONFETTI_COLORS[ui.theme] || CONFETTI_COLORS.latte
  confetti.value = Array.from({ length: 24 }, (_, i) => ({
    id: ++confettiSeq,
    left: 6 + Math.random() * 88,
    delay: Math.random() * 0.16,
    duration: 1.4 + Math.random() * 1.1,
    color: colors[i % colors.length],
    rotate: Math.random() * 720 - 360,
    drift: Math.random() * 140 - 70,
    round: i % 3 === 0,
    size: 6 + Math.random() * 6,
  }))
  window.setTimeout(() => {
    confetti.value = []
  }, 2800)
}

const liked = ref(false)
const faved = ref(false)

const heat = computed(() => dish.value?.heat ?? 0)

// 人气榜：从接口拿全量菜品，按热度排序取前 5
const dishes = ref([])
const hot = computed(() =>
  [...dishes.value].sort((a, b) => (b.heat || 0) - (a.heat || 0)).slice(0, 5),
)

onMounted(async () => {
  // 记着的价位如果不在档位表里（旧版本留下的），就当没选
  if (priceKey.value && !PRICE_RANGES.some((p) => p.key === priceKey.value)) {
    priceKey.value = ''
    writeStore(PRICE_KEY, '')
  }
  try {
    const [list, groupList] = await Promise.all([listDishes(), listDishTags({ level: 1 })])
    dishes.value = list
    groups.value = groupList
    // 记着的一级标签如果没菜了，就退回第一个（美食）
    if (!groupList.some((g) => g.name === group.value)) {
      group.value = groupList[0]?.name || ''
      writeStore(GROUP_KEY, group.value)
    }
    await loadSubTags()
  } catch {
    dishes.value = []
  }
})

const recent = computed(() => ui.eaten.slice(0, 3))

/** 底部提示里的「当前范围」：来源 · 一级标签 · 二级标签 · 价位 拼成一行 */
const scopeText = computed(() => {
  const parts = [SOURCES.find((s) => s.key === source.value)?.label || '全部']
  // 「想吃·吃过」不叠标签和价位筛选，范围里也就不写
  if (source.value === 'mine') return parts.join(' · ')
  if (group.value) parts.push(group.value)
  if (tag.value) parts.push(`只要${tag.value}`)
  if (priceRange.value) parts.push(priceRange.value.label)
  return parts.join(' · ')
})

/** 没抽到时说清是哪几层条件卡住了 */
const emptyHint = computed(() => {
  // 个人来源空的时候，直接告诉用户怎么把候选池填起来
  if (source.value === 'mine') return '还没有想吃的或吃过的菜，先去点赞、收藏或记一笔'
  const filtered = source.value !== 'all' || group.value || tag.value || priceRange.value
  return filtered ? `「${scopeText.value}」这个组合暂时没有菜，换个条件试试` : '这个范围暂时没有菜'
})

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

/** 图片加载失败（老数据指向已清空的文件）就把相片收起来，别留一个空框 */
function dropPhoto() {
  if (dish.value) dish.value.image = ''
}

/** 接口会带 liked / favorited；没带就查本地状态 */
function syncFlags(d) {
  if (!d) {
    liked.value = false
    faved.value = false
    return
  }
  liked.value = Boolean(d.liked ?? ui.likes?.[d.id])
  faved.value = Boolean(d.favorited ?? ui.favorites?.[d.id])
}

async function roll() {
  if (rolling.value) return
  enableShake() // 顺便申请动作权限：iOS 必须放在用户手势里
  if (navigator.vibrate) navigator.vibrate(15)

  rolling.value = true
  await sleep(520) // 与 CSS 里的 --draw-dur 对齐
  try {
    const picked = await pickRandom(source.value, {
      // 个人来源不叠标签/价位：抽的是自己点过赞、收藏或记过的全部菜
      category: source.value === 'mine' ? '' : group.value,
      tag: source.value === 'mine' ? '' : tag.value,
      priceMin: source.value === 'mine' ? null : (priceRange.value?.min ?? null),
      priceMax: source.value === 'mine' ? null : (priceRange.value?.max ?? null),
      exclude: eatenDishIds(),
    })
    if (!picked) {
      toast(emptyHint.value)
      return
    }
    dish.value = picked
    drawSeq.value += 1
    syncFlags(picked)
    pushEaten(picked)
    burstConfetti()
  } catch (err) {
    toast(err?.message || '抽签失败，请稍后再试')
  } finally {
    rolling.value = false
  }
  if (navigator.vibrate) navigator.vibrate(8) // 结果落定时补一次轻震
}

function needLogin(err) {
  if (err?.status === 401) {
    toast('请先登录')
    router.push({ path: '/login', query: { redirect: '/' } })
    return true
  }
  return false
}

async function like() {
  if (!dish.value) return
  try {
    liked.value = await toggleLike('dish', dish.value.id)
    toast(liked.value ? '已点赞' : '已取消点赞')
  } catch (err) {
    if (!needLogin(err)) toast(err?.message || '操作失败')
  }
}

async function fav() {
  if (!dish.value) return
  try {
    faved.value = await toggleFavorite('dish', dish.value.id)
    toast(faved.value ? '已收藏，去「我的」查看' : '已取消收藏')
  } catch (err) {
    if (!needLogin(err)) toast(err?.message || '操作失败')
  }
}

// ---- 手机甩动抽签（HTTPS 下才可用，按钮始终兜底） ----
// motionState：unknown 还没试过 / on 已生效 / off 不支持或被拒
const motionState = ref('unknown')
let motionBound = false

/** 绑定 devicemotion；返回是否绑定成功 */
async function enableShake() {
  if (motionBound) return true
  if (typeof window === 'undefined' || typeof DeviceMotionEvent === 'undefined') {
    motionState.value = 'off'
    return false
  }
  // iOS 13+ 必须在用户手势里申请权限；不在手势里调用会抛异常
  if (typeof DeviceMotionEvent.requestPermission === 'function') {
    try {
      const res = await DeviceMotionEvent.requestPermission()
      if (res !== 'granted') {
        motionState.value = 'denied'
        return false
      }
    } catch {
      // iOS：不在用户手势里调用会抛错，等用户点一次按钮再申请
      motionState.value = 'needsTap'
      return false
    }
  }

  motionBound = true
  motionState.value = 'on'

  let lastTs = 0
  let lastMag = 0
  window.addEventListener('devicemotion', (e) => {
    // 有 acceleration 用加速度，没有就退回含重力的那个
    const a = e.acceleration || e.accelerationIncludingGravity
    if (!a) return
    const mag = Math.abs(a.x || 0) + Math.abs(a.y || 0) + Math.abs(a.z || 0)
    const now = Date.now()
    // 甩动 = 绝对值够大，或者一帧之内突变很大（轻甩也能触发）
    const shake = mag > 26 || mag - lastMag > 14
    lastMag = mag
    if (shake && now - lastTs > 800) {
      lastTs = now
      roll()
    }
  })
  return true
}

// 安卓不用授权，进页面就能用。
// iOS 13+ 的 requestPermission() 必须发生在用户手势里，页面初始化时调用必定失败，
// 所以这里再挂一次性的「点哪儿都算」监听：用户随手点页面一下就完成授权，
// 不必非得点「抽一道」。
onMounted(async () => {
  if (!isMobile.value) return
  const ok = await enableShake()
  if (ok) return

  const once = () => {
    window.removeEventListener('pointerdown', once)
    window.removeEventListener('touchstart', once)
    enableShake()
  }
  window.addEventListener('pointerdown', once, { passive: true })
  window.addEventListener('touchstart', once, { passive: true })
})
</script>

<template>
  <div class="page home">
    <!-- 手帐主卡：米白波点纸框 + 棕纸内页 + 胶带枝叶 + 贴纸 -->
    <section class="promo-banner">
      <!-- 贴纸贴在纸张外框角上，不压正文 -->
      <span class="sticker sticker-cup" aria-hidden="true">{{ stickerTop }}</span>
      <span class="sticker sticker-cake" aria-hidden="true">{{ stickerBottom }}</span>
      <div class="dotted-frame">
        <div class="frame-body">
          <span class="tape-sprig tape-top" aria-hidden="true"></span>
          <span class="tape-sprig tape-bottom" aria-hidden="true"></span>
          <div class="banner-copy">
            <div class="banner-tag"><span class="tag-flash">⚡</span> 每日精选</div>
            <h1>今天吃<span>什么</span>？</h1>
            <p>选择困难？一键随机，摇到就吃</p>
            <div class="banner-points">
              <span><i>✓</i> 全网排名</span>
              <span><i>✓</i> 人气加权</span>
              <span><i>✓</i> 学生认证</span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <nav class="category-nav card" aria-label="推荐范围">
      <button
        v-for="s in SOURCES"
        :key="s.key"
        class="category"
        :class="{ active: source === s.key }"
        @click="selectSource(s.key)"
      >
        <span class="category-icon">{{ s.emoji }}</span>
        <span class="category-label">{{ s.label }}</span>
      </button>
    </nav>

    <!-- 一级标签：今天想享受什么，每道菜都有归属，必选 -->
    <section v-if="groups.length && source !== 'mine'" class="group-nav card" aria-label="今天想享受">
      <div class="tag-head">
        <span class="tag-label">今天想享受</span>
        <span class="tag-note">
          {{ groups.find((g) => g.name === group)?.dishCount || 0 }} 道可选
        </span>
      </div>
      <div class="tag-chips">
        <button
          v-for="g in groups"
          :key="g.name"
          class="chip group-chip"
          :class="{ active: group === g.name }"
          @click="selectGroup(g.name)"
        >
          <span class="chip-emoji" aria-hidden="true">{{ GROUP_ICON[g.name] || '🍽️' }}</span>
          {{ g.name }}
        </button>
      </div>
    </section>

    <!-- 二级标签：只有「美食」这类有口味可挑的才出现；奶茶/甜点不弹这个框 -->
    <section v-if="tags.length && source !== 'mine'" class="tag-nav card" aria-label="口味标签">
      <div class="tag-head">
        <span class="tag-label">口味</span>
        <span class="tag-note">
          {{ tag ? `只会抽到带「${tag}」的菜` : '不挑也行，随便抽' }}
        </span>
      </div>
      <div class="tag-chips">
        <button class="chip" :class="{ active: !tag }" @click="pickTag('')">不限</button>
        <button
          v-for="t in tags"
          :key="t.name"
          class="chip"
          :class="{ active: tag === t.name }"
          @click="pickTag(t.name)"
        >
          {{ t.name }}
        </button>
      </div>
    </section>

    <!-- 价位：预算筛选，档位两端都含；不选就是不限 -->
    <section v-if="source !== 'mine'" class="tag-nav price-nav card" aria-label="价位">
      <div class="tag-head">
        <span class="tag-label">预算</span>
        <span class="tag-note">
          {{ priceRange ? `只抽 ${priceRange.label}的菜` : '不挑也行，随便抽' }}
        </span>
      </div>
      <div class="tag-chips price-chips">
        <button class="chip" :class="{ active: !priceRange }" @click="pickPrice('')">不限</button>
        <button
          v-for="p in PRICE_RANGES"
          :key="p.key"
          class="chip"
          :class="{ active: priceKey === p.key }"
          @click="pickPrice(p.key)"
        >
          {{ p.label }}
        </button>
      </div>
    </section>

    <div class="home-grid">
      <section class="draw card">
        <div class="slot" :class="{ rolling }" :aria-busy="rolling" aria-live="polite">
          <span class="slot-frame" aria-hidden="true"></span>
          <div class="confetti-layer" aria-hidden="true">
            <i
              v-for="b in confetti"
              :key="b.id"
              class="confetti"
              :class="{ round: b.round }"
              :style="{
                left: b.left + '%',
                background: b.color,
                width: b.size + 'px',
                height: (b.round ? b.size : b.size * 1.7) + 'px',
                '--delay': b.delay + 's',
                '--dur': b.duration + 's',
                '--rot': b.rotate + 'deg',
                '--drift': b.drift + 'px',
              }"
            />
          </div>

          <div v-if="rolling" key="rolling" class="slot-inner slot-wait">
            <p class="slot-name slot-name--quiet">抽签中</p>
          </div>

          <div v-else-if="dish" :key="`${dish.id}-${drawSeq}`" class="slot-inner slot-dish">
              <div class="slot-body" :class="{ 'has-photo': dish.image }">
                <!-- 有图的菜直接摆照片：白边 + 胶带，像贴在手帐上的一张小相片 -->
                <figure v-if="dish.image" class="dish-photo">
                  <img :src="dish.image" :alt="dish.name" decoding="async" @error="dropPhoto" />
                </figure>

                <div class="slot-copy">
                  <p class="slot-no num">第 {{ drawSeq }} 次</p>
                  <h2 class="slot-name">{{ dish.name }}</h2>
                  <p v-if="dish.shop" class="slot-shop">{{ dish.shop.name }}</p>
                  <p v-if="dish.shop?.location" class="slot-loc">{{ dish.shop.location }}</p>

                  <ul class="slot-meta">
                    <li v-if="dish.price != null" class="price num">¥{{ dish.price }}</li>
                    <li v-if="dish.category">{{ dish.category }}</li>
                    <li v-if="dish.sourceLabel">{{ dish.sourceLabel }}</li>
                    <li v-if="!dish.fromCheckin" class="heat">
                      热度 <span class="num">{{ heat }}</span>
                    </li>
                    <li v-if="dish.fromCheckin && dish.checkinWho">@{{ dish.checkinWho }} 的打卡</li>
                  </ul>

                  <p class="slot-desc">{{ dish.desc }}</p>

                  <ul v-if="dish.categoryTag || dish.tags?.length" class="slot-tags">
                    <li v-if="dish.categoryTag" class="slot-tag group">{{ dish.categoryTag }}</li>
                    <li
                      v-for="t in dish.tags || []"
                      :key="t"
                      class="slot-tag"
                      :class="{ hit: t === tag }"
                    >
                      {{ t }}
                    </li>
                  </ul>
                </div>
              </div>
            </div>

          <div v-else key="empty" class="slot-inner slot-wait">
            <p class="slot-name slot-name--quiet">还未抽签</p>
            <p class="slot-loc">点击“抽一道”开始抽签</p>
          </div>
        </div>

        <UButton
          class="shake-btn"
          type="primary"
          size="large"
          block
          :disabled="rolling"
          @click="roll"
        >
          {{ rolling ? '抽签中…' : dish ? '再抽一道' : '抽一道' }}
        </UButton>

        <p class="hint">
          <template v-if="isMobile && motionState === 'on'">也可以直接甩动手机。</template>
          <template v-else-if="isMobile && motionState === 'needsTap'">点一下页面任意位置，授权「运动与方向」后就能甩动抽签。</template>
          <template v-else-if="isMobile && motionState === 'denied'">甩动权限被拒绝，点按钮抽也一样。</template>
          <template v-else-if="isMobile && motionState === 'off'">这个设备不支持甩动，点按钮抽也一样。</template>
          <template v-else-if="isMobile">点按钮抽签，或甩一下手机。</template>
          当前范围
          <b>{{ scopeText }}</b>
        </p>

        <div v-if="dish" class="result-actions">
          <template v-if="dish.id">
            <UButton plain size="small" @click="fav">{{ faved ? '已收藏' : '收藏' }}</UButton>
            <UButton plain size="small" @click="like">{{ liked ? '已点赞' : '点赞' }}</UButton>
            <UButton plain size="small" @click="router.push(`/dish/${dish.id}`)">
              {{ dish.commentCount ? `评论 ${dish.commentCount}` : '评论' }}
            </UButton>
          </template>
          <UButton plain size="small" @click="router.push('/checkin')">去打卡</UButton>
        </div>
      </section>

      <!-- 移动端专属：最近抽到（横向滑动，桌面隐藏） -->
      <section v-if="recent.length" class="recent-rail">
        <div class="section-head">
          <h2>最近抽到</h2>
          <span class="sub">已自动避开</span>
        </div>
        <ul class="rail">
          <li v-for="(d, i) in recent" :key="d.id" class="rail-item" :style="{ '--i': i }">
            <span class="rail-name">{{ d.name }}</span>
            <span class="rail-price num">¥{{ d.price }}</span>
          </li>
        </ul>
      </section>

      <aside class="side">
        <section class="side-card card">
          <div class="section-head">
            <h2>本周人气</h2>
            <span class="sub">点赞 + 收藏</span>
          </div>
          <ul class="rank">
            <li v-for="(d, i) in hot" :key="d.id">
              <span class="no num" :class="{ 'no-top': i === 0 }">{{ i + 1 }}</span>
              <span class="rank-name">{{ d.name }}</span>
              <span class="rank-heat num">{{ d.heat }}</span>
            </li>
          </ul>
        </section>

        <section v-if="recent.length" class="side-card card side-recent">
          <div class="section-head">
            <h2>最近摇到</h2>
            <span class="sub">已自动避开</span>
          </div>
          <ul class="recent">
            <li v-for="d in recent" :key="d.id">
              <span class="rank-name">{{ d.name }}</span>
              <span class="rank-heat num">{{ d.price }} 元</span>
            </li>
          </ul>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.home {
  --draw-dur: 0.52s;
  --rise-dur: 0.38s;
  --hot: var(--brand-strong);
  --hot-deep: var(--kraft-deep);
  --gold: var(--brand-2);
}

/* ---------- 手帐主卡（波点纸框 + 棕纸内页） ---------- */
.promo-banner {
  position: relative;
  margin-bottom: 18px;
}

.frame-body {
  position: relative;
  min-height: 208px;
  padding: 36px 36px;
  color: var(--cream);
}

.tape-top {
  position: absolute;
  top: 5px;
  left: 26px;
  right: 26px;
}

.tape-bottom {
  position: absolute;
  bottom: 5px;
  left: 26px;
  right: 26px;
}

/* 贴纸：右上角贴纸面留白，左下角压在纸框边，对角呼应且都不压正文 */
.sticker {
  font-family: "Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji", sans-serif;
}

.sticker-cup {
  position: absolute;
  top: 18px;
  right: 26px;
  z-index: 2;
  font-size: 32px;
  transform: rotate(8deg);
}

.sticker-cake {
  position: absolute;
  bottom: -9px;
  left: 16px;
  z-index: 2;
  font-size: 30px;
  transform: rotate(-7deg);
}

.banner-copy {
  position: relative;
  z-index: 1;
  max-width: 66%;
}

.banner-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
  padding: 6px 12px;
  border-radius: 999px;
  background: rgba(244, 237, 217, 0.16);
  border: 1px solid rgba(244, 237, 217, 0.3);
  margin-bottom: 14px;
}

.tag-flash { font-size: 13px; }

.banner-copy h1 {
  font-family: var(--font-hand);
  font-size: 42px;
  font-weight: 700;
  line-height: 1.15;
  letter-spacing: 0.01em;
  color: var(--cream);
  text-shadow: 0 2px 8px rgba(60, 30, 18, 0.25);
}
.banner-copy h1 span { color: var(--brand-2); }

.banner-copy > p {
  margin-top: 8px;
  font-size: 16px;
  font-weight: 500;
  opacity: 0.96;
}

.banner-points {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  margin-top: 20px;
}
.banner-points span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
}
.banner-points i {
  font-style: normal;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 17px;
  height: 17px;
  border-radius: 50%;
  background: var(--cream);
  color: var(--kraft-deep);
  font-size: 11px;
  font-weight: 800;
}

.category-nav {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 4px;
  padding: 16px 6px;
  margin-bottom: 18px;
}

.category {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 6px 0;
  min-width: 0;
  border: none;
  background: transparent;
  border-radius: 14px;
  transition: transform var(--dur-fast) var(--ease-out), background var(--dur-fast) var(--ease-out);
}
.category:hover { transform: translateY(-3px); background: var(--brand-soft); }
.category.active { background: var(--surface-soft); }

.category-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  font-size: 22px;
  border-radius: 15px;
  background: linear-gradient(145deg, var(--brand-soft), var(--surface-soft));
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.8), 0 4px 10px rgba(138, 90, 68, 0.14);
  transition: all var(--dur-fast) var(--ease-out);
}
.category.active .category-icon {
  background: var(--brand-grad);
  box-shadow: 0 6px 16px var(--brand-glow);
  transform: scale(1.06);
}
.category-label { font-size: 12px; font-weight: 600; color: var(--ink-soft); white-space: nowrap; }
.category.active .category-label { color: var(--hot); font-weight: 700; }

@media (max-width: 400px) {
  .category-nav { gap: 2px; padding: 14px 4px; }
  .category-icon { width: 38px; height: 38px; font-size: 19px; border-radius: 13px; }
  .category-label { font-size: 10.5px; }
}

/* ---------- 一级标签框（今天想享受：美食 / 奶茶 / 甜点） ---------- */
.group-nav {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 18px;
  margin-bottom: 12px;
}

.group-chip {
  gap: 6px;
  padding: 8px 16px;
  font-weight: 600;
}

.chip-emoji {
  font-family: "Segoe UI Emoji", "Apple Color Emoji", "Noto Color Emoji", sans-serif;
  font-size: 15px;
  line-height: 1;
}

/* ---------- 二级标签框（口味：微辣 / 偏甜 …） ---------- */
.tag-nav {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 14px 18px;
  margin-bottom: 18px;
}

.tag-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}

.tag-label {
  font-size: 13px;
  font-weight: 700;
  color: var(--ink-soft);
  letter-spacing: 0.04em;
}

.tag-note {
  font-size: var(--fs-xs);
  color: var(--muted);
}

.tag-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.tag-chips .chip {
  padding: 7px 12px;
  font-size: var(--fs-sm);
}

/* ---------- 价位框（预算：0–10 / 10–20 / 30 以上） ---------- */
.price-chips .chip {
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.01em;
}

.price-chips .chip.active {
  box-shadow: 0 4px 12px var(--brand-glow);
}

/* ---------- 主栅格 ---------- */
.home-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(260px, 0.85fr);
  gap: 18px;
  align-items: start;
}

.draw {
  display: flex;
  flex-direction: column;
}

/* 横向滑动的子项会把 grid 的自动最小尺寸撑大，必须显式归零，否则整页横向溢出 */
.draw,
.recent-rail {
  min-width: 0;
}

/* ---------- 抽签面板：一张菜单卡 ---------- */

.slot {
  position: relative;
  border: 1px solid var(--line);
  border-radius: var(--radius-lg);
  background: var(--surface);
  min-height: 250px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 16px;
  overflow: hidden;
}

/* 内圈虚线：食堂贴纸/菜单牌的那种框，比阴影便宜也更好看 */
.slot-frame {
  position: absolute;
  inset: 9px;
  border: 1px dashed var(--line);
  border-radius: 2px;
  pointer-events: none;
  opacity: 0;
  background: radial-gradient(circle at 50% 46%, var(--brand-glow) 0%, transparent 62%);
}
.slot::after {
  content: '';
  position: absolute;
  inset: 0;
  z-index: 2;
  pointer-events: none;
  opacity: 0;
  transform: translateX(-120%);
  background: linear-gradient(105deg, transparent 32%, rgba(255, 255, 255, 0.75) 48%, transparent 64%);
}
.slot.rolling { animation: slot-flow var(--draw-dur) var(--ease-out) both; }
.slot.rolling::before { animation: aura-pulse var(--draw-dur) var(--ease-out) both; }
.slot.rolling::after { animation: sheen-sweep var(--draw-dur) var(--ease-out) both; }

@keyframes slot-flow {
  0% { background-position: 0% 50%; }
  55% { background-position: 100% 50%; }
  100% { background-position: 0% 50%; }
}
@keyframes aura-pulse {
  0% { opacity: 0; transform: scale(0.9); }
  35% { opacity: 0.9; transform: scale(1); }
  70% { opacity: 0.45; transform: scale(1.06); }
  100% { opacity: 0; transform: scale(1.02); }
}
@keyframes sheen-sweep {
  0% { opacity: 0; transform: translateX(-120%); }
  20% { opacity: 1; }
  70% { opacity: 0.9; transform: translateX(120%); }
  100% { opacity: 0; transform: translateX(120%); }
}

.confetti-layer { position: absolute; inset: 0; z-index: 3; pointer-events: none; overflow: hidden; border-radius: inherit; }
.confetti {
  position: absolute; top: -14px; display: block; border-radius: 2px; opacity: 0;
  animation: confetti-fall var(--dur) var(--ease-out) var(--delay) forwards;
}
.confetti.round { border-radius: 50%; }
@keyframes confetti-fall {
  0% { opacity: 0; transform: translate3d(0, -10px, 0) rotate(0); }
  8% { opacity: 1; }
  100% { opacity: 0; transform: translate3d(var(--drift), 320px, 0) rotate(var(--rot)); }
}

.slot.rolling .slot-frame {
  border-color: var(--brand-line);
}

.slot-inner {
  position: relative;
  text-align: center;
  padding: 30px 22px;
  width: 100%;
}

/* ---------- 结果卡：左照片 + 右信息 ---------- */
.slot-body {
  display: grid;
  grid-template-columns: 1fr;
  gap: 16px;
  align-items: center;
}

/* 有图才两列；没图的菜（比如清单里没配图的那道）保持原来的居中单列 */
.slot-body.has-photo {
  grid-template-columns: minmax(0, 200px) minmax(0, 1fr);
  gap: 22px;
  text-align: left;
}

.slot-copy {
  min-width: 0;
}

.slot-body.has-photo .slot-meta,
.slot-body.has-photo .slot-tags {
  justify-content: flex-start;
}

.slot-body.has-photo .slot-desc {
  margin-left: 0;
  margin-right: 0;
}

/* 照片：米白相纸 + 顶部一小段和纸胶带，轻微倾斜 */
.dish-photo {
  position: relative;
  margin: 0;
  padding: 7px 7px 9px;
  background: var(--cream);
  border-radius: 4px;
  box-shadow: var(--shadow-sm);
  transform: rotate(-1.4deg);
}

.dish-photo img {
  display: block;
  width: 100%;
  aspect-ratio: 1 / 1;
  object-fit: cover;
  border-radius: 2px;
  background: var(--surface-soft);
  /* 商品图大多是白底，加一圈细线才看得出这是一张相片 */
  outline: 1px solid var(--line);
  outline-offset: -1px;
}

.dish-photo::before {
  content: '';
  position: absolute;
  top: -9px;
  left: 50%;
  width: 64px;
  height: 15px;
  transform: translateX(-50%) rotate(-2.5deg);
  background: rgba(233, 180, 76, 0.55);
  border-left: 1px dashed rgba(255, 255, 255, 0.5);
  border-right: 1px dashed rgba(255, 255, 255, 0.5);
}

.slot-no {
  font-size: 11px;
  letter-spacing: 0.08em;
  color: var(--muted);
  margin-bottom: 10px;
}

.slot-name {
  font-size: var(--fs-xl);
  font-family: var(--font-serif);
  font-weight: 600;
  line-height: 1.35;
}

.slot-name--quiet {
  color: var(--ink-quiet);
  font-weight: 400;
}

.slot-shop {
  margin-top: 10px;
  font-size: var(--fs-base);
  color: var(--ink-soft);
}

.slot-loc {
  margin-top: 4px;
  font-size: var(--fs-xs);
  color: var(--muted);
}

/* 元信息用一行"·"分隔的文字，而不是一排彩色胶囊 */
.slot-meta {
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: center;
  gap: 0;
  margin: 14px 0 0;
  padding: 0;
  font-size: var(--fs-xs);
  color: var(--ink-soft);
}

.slot-meta li + li::before {
  content: '·';
  margin: 0 9px;
  color: var(--muted);
}

.price {
  font-size: var(--fs-md);
  color: var(--brand);
}

.heat {
  color: var(--muted);
}

.slot-desc {
  margin-top: 14px;
  font-size: var(--fs-sm);
  color: var(--muted);
  line-height: 1.7;
  max-width: 34em;
  margin-left: auto;
  margin-right: auto;
}

/* 菜上的标签：抽到就写在这儿，命中的那一个填色 */
.slot-tags {
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 6px;
  margin: 12px 0 0;
  padding: 0;
}

.slot-tag {
  padding: 4px 10px;
  border: 1px dashed var(--brand-line);
  border-radius: var(--radius-pill);
  background: var(--brand-soft);
  color: var(--brand);
  font-size: var(--fs-xs);
  line-height: 1.3;
}

.slot-tag.hit {
  border-style: solid;
  border-color: transparent;
  background: var(--brand-grad);
  color: #fff;
}

/* 一级标签（美食/奶茶/甜点）：素一点，别和选中的口味抢色 */
.slot-tag.group {
  border-style: solid;
  border-color: var(--line);
  background: var(--surface-soft);
  color: var(--ink-soft);
}

/* 结果入场：一次性淡入 + 4px 位移，不做离场动画（避免 out-in 卡住新内容） */
.slot-dish {
  animation: slot-in 0.18s var(--ease-out);
}

.slot-wait {
  animation: slot-in 0.12s linear;
}

/* 只动位置不动透明度：动画被节流时内容依然可见，不会出现"空卡片" */
@keyframes slot-in {
  from {
    transform: translateY(4px);
  }
  to {
    transform: translateY(0);
  }
}

.shake-btn {
  max-width: 320px;
  margin: 0 auto;
}

.hint {
  margin-top: 12px;
  font-size: var(--fs-xs);
  color: var(--muted);
  text-align: center;
}

.hint b {
  color: var(--ink-soft);
  font-weight: 600;
}

.result-actions {
  display: flex;
  gap: 8px;
  margin-top: 14px;
  justify-content: center;
}

/* ---------- 侧栏 ---------- */

.side {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.rank,
.recent {
  list-style: none;
  margin: 0;
  padding: 0;
}

.rank li,
.recent li {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px solid var(--line);
  font-size: var(--fs-sm);
}

.rank li:last-child,
.recent li:last-child {
  border-bottom: none;
  padding-bottom: 0;
}

/* 名次只用等宽数字，第一名给朱红，不再做彩色方块 */
.no {
  width: 16px;
  color: var(--muted);
  font-size: var(--fs-xs);
  flex-shrink: 0;
}

.no-top {
  color: var(--brand);
}

.rank-name {
  flex: 1;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rank-heat {
  font-size: var(--fs-xs);
  color: var(--muted);
}

/* ---------- 最近抽到（移动端横向滑动条） ---------- */

.recent-rail {
  display: none;
}

.rail {
  list-style: none;
  margin: 0;
  padding: var(--space-4) 0 var(--space-8);
  display: flex;
  gap: 8px;
  overflow-x: auto;
  scroll-snap-type: x proximity;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: none;
}

.rail::-webkit-scrollbar {
  display: none;
}
.rail-item {
  flex: 0 0 auto;
  width: 124px;
  scroll-snap-align: start;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.rail-name {
  font-size: var(--fs-sm);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rail-price {
  font-size: var(--fs-xs);
  color: var(--brand);
}

@media (max-width: 820px) {
  .frame-body { min-height: 176px; padding: 28px 22px; }
  .banner-copy { max-width: 90%; }
  .banner-copy h1 { font-size: 26px; }
  .banner-copy > p { font-size: 13px; }
  .banner-points { margin-top: 14px; gap: 6px 12px; }
  .banner-points span { font-size: 11px; }
  .sticker-cup { font-size: 26px; top: 14px; right: 12px; }
  .sticker-cake { font-size: 24px; bottom: -8px; left: 8px; }
  .confetti { display: none; }
  .category-nav { padding: 14px 4px; gap: 0; }
  .category-icon { width: 46px; height: 46px; font-size: 22px; border-radius: 14px; }
  .category-label { font-size: 11px; }
  .tag-nav { padding: 12px 14px; gap: 8px; }
  .group-nav { padding: 12px 14px; gap: 8px; }
  .group-chip { padding: 7px 13px; font-size: 12px; }
  .tag-head { flex-wrap: wrap; align-items: baseline; gap: 2px 8px; }
  .tag-chips { gap: 6px; }
  .tag-chips .chip { padding: 6px 10px; font-size: 12px; }
  .home-grid {
    grid-template-columns: 1fr;
  }
  .slot {
    min-height: 250px;
  }
  /* 手机上照片垫在上面、信息在下面，回到居中排版 */
  .slot-body.has-photo {
    grid-template-columns: 1fr;
    gap: 16px;
    text-align: center;
  }
  .slot-body.has-photo .slot-meta,
  .slot-body.has-photo .slot-tags {
    justify-content: center;
  }
  .slot-body.has-photo .slot-desc {
    margin-left: auto;
    margin-right: auto;
  }
  .dish-photo {
    max-width: 230px;
    margin: 0 auto;
  }
  .shake-btn {
    max-width: none;
  }
  .slot-name {
    font-size: 20px;
  }
  .result-actions {
    justify-content: stretch;
    flex-wrap: wrap;
  }
  .result-actions > * {
    flex: 1;
  }

  /* 移动端才显示横向条，并让两侧出血到屏幕边缘 */
  .recent-rail {
    display: block;
  }
  .recent-rail .rail {
    margin: 0 -14px;
    padding: var(--space-4) 14px var(--space-8);
  }
  /* 桌面侧栏那张「最近摇到」在手机上收起来，避免和横向条重复 */
  .side-recent {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .slot-dish,
  .slot-wait {
    animation: none;
  }
}
</style>
