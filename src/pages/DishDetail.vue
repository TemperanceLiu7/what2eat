<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { addDishComment, getDish, listDishComments } from '@/api'
import { isLoggedIn, isMuted, isVerified, mutedUntilText, ui } from '@/stores/app'
import { fmtTime } from '@/utils/format'
import { readImage } from '@/utils/image'
import { toast } from '@/composables/useToast'
import UButton from '@/ui/UButton.vue'

const route = useRoute()
const router = useRouter()

const MAX_CHARS = 100
const PAGE_SIZE = 20

const dishId = computed(() => Number(route.params.id) || 0)
const dish = ref(null)
const dishLoading = ref(true)
const dishError = ref('')

const comments = ref([])
const total = ref(0)
const page = ref(1)
const loadingComments = ref(false)
const commentsError = ref('')

const text = ref('')
const image = ref('')
const busy = ref(false)
const picking = ref(false)

// 按「字符」计数（emoji 算 1 个），与后端 Python len() 的口径一致
const textLen = computed(() => [...text.value].length)
// 与打卡同规格：登录 + 学号核验 + 未禁言才能发
const canSubmit = computed(
  () =>
    !busy.value &&
    isVerified.value &&
    !isMuted.value &&
    (textLen.value > 0 || Boolean(image.value)),
)
const myName = computed(() => ui.user?.name || ui.user?.username || '')

async function loadDish() {
  dishLoading.value = true
  dishError.value = ''
  try {
    dish.value = await getDish(dishId.value)
    if (!dish.value) dishError.value = '这道菜找不到了'
  } catch (err) {
    dishError.value = err?.message || '菜品加载失败'
  } finally {
    dishLoading.value = false
  }
}

/** reset=true 从第一页重新拉，否则接着下一页 */
async function loadComments({ reset = false } = {}) {
  if (loadingComments.value) return
  loadingComments.value = true
  commentsError.value = ''
  const nextPage = reset ? 1 : page.value + 1
  try {
    const res = await listDishComments(dishId.value, { page: nextPage, pageSize: PAGE_SIZE })
    comments.value = reset ? res.items : [...comments.value, ...res.items]
    total.value = res.total
    page.value = nextPage
  } catch (err) {
    commentsError.value = err?.message || '评论加载失败'
  } finally {
    loadingComments.value = false
  }
}

function refresh() {
  text.value = ''
  image.value = ''
  loadDish()
  loadComments({ reset: true })
}

onMounted(refresh)
watch(dishId, (id) => {
  if (id) refresh()
})

function onTextInput() {
  if (textLen.value > MAX_CHARS) text.value = [...text.value].slice(0, MAX_CHARS).join('')
}

async function onFile(e) {
  const file = e.target.files?.[0]
  e.target.value = '' // 允许再次选择同一张图
  if (!file) return
  if (!file.type.startsWith('image/')) {
    toast('只能选图片文件')
    return
  }
  picking.value = true
  try {
    image.value = await readImage(file, 900, 0.72)
  } catch (err) {
    toast(err?.message || '图片读取失败')
  } finally {
    picking.value = false
  }
}

function gotoLogin() {
  router.push({ path: '/login', query: { redirect: route.fullPath } })
}

async function submit() {
  if (!canSubmit.value) return
  if (textLen.value > MAX_CHARS) {
    toast(`评论最多 ${MAX_CHARS} 个字符`)
    return
  }
  busy.value = true
  try {
    const res = await addDishComment(dishId.value, {
      text: text.value.trim(),
      image: image.value,
    })
    if (!res.ok) {
      if (res.code === 'UNAUTHORIZED') {
        toast('登录后才能评论，请先登录')
        gotoLogin()
        return
      }
      toast(res.message || '评论没发出去，请重试')
      return
    }
    if (res.comment) comments.value.unshift(res.comment)
    total.value = res.total ?? total.value + 1
    if (dish.value) dish.value.commentCount = total.value
    text.value = ''
    image.value = ''
    toast('评论已发表')
  } finally {
    busy.value = false
  }
}

function avatarOf(c) {
  const who = c?.who || ''
  return [...who][0] || '🍚'
}
</script>

<template>
  <div class="page dish-detail">
    <button class="back" type="button" @click="router.back()">← 返回</button>

    <section v-if="dishLoading" class="card empty">菜品加载中…</section>
    <section v-else-if="!dish" class="card empty">
      {{ dishError || '这道菜找不到了' }}
      <div class="empty-actions">
        <UButton plain size="small" @click="router.push('/draw')">回去再抽一道</UButton>
      </div>
    </section>

    <section v-else class="card hero">
      <div class="hero-thumb">
        <img v-if="dish.image" :src="dish.image" :alt="dish.name" />
        <span v-else class="hero-emoji">{{ dish.emoji || '🍽️' }}</span>
      </div>

      <div class="hero-body">
        <h1>{{ dish.name }}</h1>
        <p class="shop">
          {{ dish.shop?.name }}
          <span v-if="dish.shop?.location">· {{ dish.shop.location }}</span>
        </p>

        <ul class="meta">
          <li class="price num">¥{{ dish.price }}</li>
          <li v-if="dish.category">{{ dish.category }}</li>
          <li>{{ dish.sourceLabel }}</li>
          <li class="heat">热度 <span class="num">{{ dish.heat }}</span></li>
        </ul>

        <p v-if="dish.desc" class="desc">{{ dish.desc }}</p>

        <span class="comment-tag">
          {{ total ? `${total} 条评论` : '还没有人评论' }}
        </span>
      </div>
    </section>

    <section v-if="dish" class="comments">
      <div class="section-head">
        <h2>大家怎么说</h2>
        <span class="sub">{{ total }} 条</span>
      </div>

      <div v-if="loadingComments && !comments.length" class="card empty">评论加载中…</div>
      <div v-else-if="commentsError && !comments.length" class="card empty">
        {{ commentsError }}
        <div class="empty-actions">
          <UButton plain size="small" @click="loadComments({ reset: true })">再试一次</UButton>
        </div>
      </div>
      <div v-else-if="!comments.length" class="card empty">还没有人评论，来做第一个</div>

      <article v-for="c in comments" :key="c.id" class="card comment">
        <span class="avatar" aria-hidden="true">{{ avatarOf(c) }}</span>
        <div class="c-body">
          <div class="c-head">
            <span class="who">{{ c.who }}<i v-if="c.isMine" class="mine">我</i></span>
            <span class="when">{{ fmtTime(c.at) }}</span>
          </div>
          <p v-if="c.text" class="c-text">{{ c.text }}</p>
          <img v-if="c.image" class="c-img" :src="c.image" alt="评论图片" />
        </div>
      </article>

      <button
        v-if="comments.length < total"
        class="more"
        type="button"
        :disabled="loadingComments"
        @click="loadComments()"
      >
        {{ loadingComments ? '加载中…' : '查看更多评论' }}
      </button>
    </section>

    <section v-if="dish" class="card compose">
      <div class="section-head">
        <h2>写评论</h2>
        <span class="sub">最多 {{ MAX_CHARS }} 个字符 · 可配 1 张图</span>
      </div>

      <div v-if="!isLoggedIn" class="login-tip">
        <p>登录后才能发表评论；看别人的评论不需要登录。</p>
        <UButton type="primary" size="small" @click="gotoLogin">去登录</UButton>
      </div>

      <div v-else-if="isMuted" class="login-tip">
        <p>
          你当前处于禁言状态<span v-if="mutedUntilText">，解禁时间：{{ mutedUntilText }}</span>，暂时不能评论。
        </p>
      </div>

      <div v-else-if="!isVerified" class="login-tip">
        <p>发表评论前需要先完成学号核验（学号 + 姓名 + 学院），和打卡、发投票一样。</p>
        <UButton type="primary" size="small" @click="gotoLogin">去核验</UButton>
      </div>

      <template v-else>
        <textarea
          v-model="text"
          class="ta"
          rows="3"
          :placeholder="`这道菜怎么样？最多 ${MAX_CHARS} 个字符`"
          @input="onTextInput"
        ></textarea>

        <div class="compose-row">
          <div class="img-area">
            <label v-if="!image" class="picker" :class="{ busy: picking }">
              <input type="file" accept="image/*" hidden @change="onFile" />
              <span class="picker-inner">{{ picking ? '处理中…' : '+ 配一张图' }}</span>
            </label>
            <template v-else>
              <img class="preview" :src="image" alt="评论配图预览" />
              <button class="remove" type="button" @click="image = ''">移除图片</button>
            </template>
          </div>
          <span class="counter" :class="{ 'at-limit': textLen >= MAX_CHARS }">
            {{ textLen }}/{{ MAX_CHARS }}
          </span>
        </div>

        <div class="compose-foot">
          <span class="whoami">
            {{ myName ? `以 ${myName}${ui.user?.studentId ? `（${ui.user.studentId}）` : ''} 的身份发表` : '' }}
          </span>
          <UButton type="primary" :disabled="!canSubmit" :loading="busy" @click="submit">
            发表评论
          </UButton>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.dish-detail {
  max-width: 880px;
  margin: 0 auto;
}

.back {
  margin-bottom: 14px;
  padding: 0;
  border: 0;
  background: none;
  font-size: 13px;
  color: var(--brand);
  cursor: pointer;
}

.back:hover {
  text-decoration: underline;
}

.empty {
  padding: 18px 16px;
  font-size: 13px;
  color: var(--muted);
  margin-bottom: 16px;
}

.empty-actions {
  margin-top: 10px;
}

/* ---------- 菜品主卡 ---------- */
.hero {
  display: grid;
  grid-template-columns: 190px minmax(0, 1fr);
  gap: 18px;
  padding: 18px;
  margin-bottom: 26px;
  position: relative;
}

.hero::before {
  content: '';
  position: absolute;
  top: -7px;
  left: 26px;
  width: 56px;
  height: 13px;
  transform: rotate(-2.5deg);
  background: color-mix(in srgb, var(--leaf) 45%, transparent);
  border-left: 1px dashed rgba(255, 255, 255, 0.5);
  border-right: 1px dashed rgba(255, 255, 255, 0.5);
  border-radius: 2px;
}

.hero-thumb {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 190px;
  height: 150px;
  border-radius: var(--radius-md);
  overflow: hidden;
  background: var(--surface-warm);
  border: 1px solid var(--line);
}

.hero-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.hero-emoji {
  font-size: 54px;
}

.hero-body {
  min-width: 0;
}

h1 {
  font-size: 24px;
  line-height: 1.3;
}

.shop {
  margin-top: 6px;
  font-size: 13px;
  color: var(--muted);
}

.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
  font-size: 12px;
  color: var(--ink-soft);
}

.meta li {
  padding: 3px 9px;
  border-radius: var(--radius-sm);
  background: var(--surface-soft);
}

.meta .price {
  color: var(--brand);
  font-weight: 600;
}

.desc {
  margin-top: 12px;
  font-size: 13px;
  color: var(--ink-soft);
  line-height: 1.7;
}

.comment-tag {
  display: inline-block;
  margin-top: 14px;
  font-size: 12px;
  padding: 3px 9px;
  border-radius: var(--radius-sm);
  background: var(--brand-soft);
  color: var(--brand);
}

/* ---------- 评论列表 ---------- */
.comments {
  margin-bottom: 26px;
}

.comment {
  display: flex;
  gap: 12px;
  padding: 12px;
  margin-bottom: 10px;
}

.avatar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 50%;
  font-size: 15px;
  background: var(--brand-soft);
  color: var(--brand);
}

.c-body {
  min-width: 0;
  flex: 1;
}

.c-head {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
}

.who {
  font-weight: 600;
}

.mine {
  margin-left: 6px;
  padding: 1px 5px;
  border-radius: var(--radius-sm);
  font-size: 10px;
  font-style: normal;
  font-weight: 400;
  background: var(--brand-soft);
  color: var(--brand);
}

.when {
  font-size: 12px;
  color: var(--muted);
  flex-shrink: 0;
}

.c-text {
  margin-top: 6px;
  font-size: 13px;
  color: var(--ink-soft);
  line-height: 1.7;
  word-break: break-word;
  white-space: pre-wrap;
}

.c-img {
  display: block;
  margin-top: 8px;
  max-width: 220px;
  max-height: 220px;
  border-radius: var(--radius-md);
  object-fit: cover;
}

.more {
  display: block;
  width: 100%;
  margin-top: 4px;
  padding: 10px;
  border: 1px dashed var(--brand-line);
  border-radius: var(--radius-md);
  background: none;
  font-size: 13px;
  color: var(--brand);
  cursor: pointer;
}

.more:disabled {
  opacity: 0.6;
  cursor: default;
}

/* ---------- 发评论 ---------- */
.compose {
  padding: 16px 18px 18px;
}

.login-tip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.login-tip p {
  font-size: 13px;
  color: var(--muted);
}

.ta {
  width: 100%;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--surface-soft);
  color: var(--ink);
  font: inherit;
  font-size: 13px;
  line-height: 1.7;
  resize: none;
  outline: none;
}

.ta:focus {
  border-color: var(--brand);
}

.compose-row {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  margin-top: 10px;
}

.img-area {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.picker {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 40px;
  padding: 0 14px;
  border: 1px dashed var(--brand-line);
  border-radius: var(--radius-md);
  background: var(--surface-warm);
  font-size: 12px;
  color: var(--brand);
  cursor: pointer;
}

.picker:hover {
  border-color: var(--brand);
}

.preview {
  width: 64px;
  height: 64px;
  border-radius: var(--radius-md);
  object-fit: cover;
}

.remove {
  border: 0;
  background: none;
  font-size: 12px;
  color: var(--muted);
  cursor: pointer;
}

.remove:hover {
  color: var(--brand);
}

.counter {
  font-size: 12px;
  color: var(--muted);
  flex-shrink: 0;
}

.counter.at-limit {
  color: var(--brand);
}

.compose-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 12px;
}

.whoami {
  font-size: 12px;
  color: var(--muted);
}

@media (max-width: 820px) {
  .hero {
    grid-template-columns: 1fr;
    gap: 12px;
    padding: 14px;
  }

  .hero-thumb {
    width: 100%;
    height: 140px;
  }

  .hero-emoji {
    font-size: 46px;
  }

  h1 {
    font-size: 20px;
  }

  .compose {
    padding: 14px;
  }

  .c-img {
    max-width: 100%;
  }
}
</style>
