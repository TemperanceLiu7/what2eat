<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { fmtTime } from '@/utils/format'
import { isLoggedIn, loadCheckins, loadPreferences, ui } from '@/stores/app'
import { deleteCheckin } from '@/api'
import { toast } from '@/composables/useToast'

const router = useRouter()
const loading = ref(false)

const pref = computed(() => ui.preferences || {})
const mine = computed(() => ui.checkins || [])

/**
 * 描述那行要不要显示：
 * - 没写描述 → 不显示
 * - 标题 / 菜名都没有时，content 本身就是列表标题，再显示一遍就是重复
 * - 描述跟标题一样（旧数据自动填过）→ 不显示
 */
function showDesc(c) {
  const text = (c.content || '').trim()
  if (!text) return false
  const head = (c.title || c.dishName || '').trim()
  if (!head) return false
  return text !== head
}

async function removeRecord(r) {
  const yes =
    typeof window !== 'undefined' && window.confirm
      ? window.confirm('删除这条记录？删了就找不回来了')
      : true
  if (!yes) return
  try {
    await deleteCheckin(r.id)
    await loadCheckins('mine')
    toast('记录已删除')
  } catch (err) {
    toast(err?.message || '删除失败')
  }
}

onMounted(async () => {
  if (!isLoggedIn.value) return
  loading.value = true
  try {
    await Promise.all([loadCheckins('mine'), loadPreferences()])
  } catch (err) {
    toast(err?.message || '个人内容加载失败')
  } finally {
    loading.value = false
  }
})

const entries = [
  {
    to: '/draw',
    title: '摇一摇',
    tone: 'brand',
  },
  {
    to: '/eat',
    title: '今天吃了啥',
    tone: 'warm',
  },
  {
    to: '/me',
    title: '我的收藏',
    tone: 'soft',
  },
]
</script>

<template>
  <div class="page personal">
    <section class="head">
      <h1>{{ isLoggedIn ? (ui.user?.username || '同学') + '，吃点什么？' : '吃点什么？' }}</h1>
    </section>

    <!-- 未登录提示 -->
    <section v-if="!isLoggedIn" class="card notice">
      <div>
        <strong>还没有登录</strong>
        <p>摇一摇不需要登录；打卡、投票、收藏需要登录并核验学号。</p>
      </div>
      <router-link to="/login" class="inline-btn">去登录 →</router-link>
    </section>

    <!-- 入口卡 -->
    <section class="entries">
      <router-link
        v-for="e in entries"
        :key="e.to"
        :to="e.to"
        class="entry card"
        :class="e.tone"
      >
        <span class="entry-body">
          <span class="entry-title">{{ e.title }}</span>
        </span>
        <span class="entry-arrow">→</span>
      </router-link>
    </section>

    <!-- 偏好画像 -->
    <section v-if="isLoggedIn" class="card pref">
      <div class="section-head">
        <h2>我的口味</h2>
        <span class="sub">来自全部记录（含私密）</span>
      </div>

      <div class="stats">
        <div class="stat">
          <span class="value">{{ pref.totalCheckins ?? 0 }}</span>
          <span class="label">总记录</span>
        </div>
        <div class="stat">
          <span class="value">{{ pref.last7Days ?? 0 }}</span>
          <span class="label">近 7 天</span>
        </div>
        <div class="stat">
          <span class="value">{{ pref.privateCount ?? 0 }}</span>
          <span class="label">仅自己可见</span>
        </div>
      </div>

      <div v-if="(pref.topDishes || []).length" class="top">
        <span class="label">常吃</span>
        <div class="chips">
          <span v-for="d in pref.topDishes" :key="d.name" class="tag">
            {{ d.name }}<em>{{ d.count }}</em>
          </span>
        </div>
      </div>
      <div v-else class="empty-pref">这里会逐步形成你的口味。</div>
    </section>

    <!-- 我的记录 -->
    <section v-if="isLoggedIn" class="block">
      <div class="section-head">
        <h2>我的记录</h2>
        <span class="sub">{{ mine.length }} 条</span>
      </div>

      <div v-if="loading" class="card empty">加载中…</div>
      <div v-else-if="!mine.length" class="card empty">
        还没有记录，去「今天吃了啥」拍一张
      </div>

      <article v-for="c in mine" :key="c.id" class="card item">
        <img v-if="c.image" :src="c.image" class="thumb" alt="" />
        <div class="item-body">
          <div class="item-head">
            <span class="name">{{ c.title || c.dishName || c.content }}</span>
            <span v-if="c.visibility === 'private'" class="lock">仅自己</span>
          </div>
          <p class="muted">@{{ c.user?.username || c.who }} · {{ fmtTime(c.at) }}</p>
          <p v-if="showDesc(c)" class="text">{{ c.content }}</p>
          <div class="item-actions">
            <button class="del" @click="removeRecord(c)">删除</button>
          </div>
        </div>
      </article>
    </section>
  </div>
</template>

<style scoped>
.item-actions {
  position: absolute;
  top: 50%;
  right: 16px;
  transform: translateY(-50%);
}

.del {
  border: none;
  background: none;
  padding: 2px 0;
  font-size: 12px;
  color: var(--muted);
  opacity: 0.85;
  cursor: pointer;
}

.del:hover {
  color: #b4453c;
  text-decoration: underline;
}

.head {
  padding: 4px 0 18px;
}

.kicker {
  font-size: 11px;
  letter-spacing: 0.18em;
  color: var(--muted);
  margin-bottom: 8px;
  text-transform: uppercase;
}

h1 {
  font-size: 26px;
}

.sub {
  margin-top: 8px;
  font-size: 14px;
  color: var(--muted);
}

.notice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 22px;
  border: 1px dashed var(--brand-line);
  background: var(--brand-soft);
  transform: rotate(-0.6deg);
}

.notice::before {
  content: '';
  position: absolute;
  top: -7px;
  left: 26px;
  width: 56px;
  height: 13px;
  transform: rotate(-2deg);
  background: color-mix(in srgb, var(--brand) 35%, transparent);
  border-left: 1px dashed rgba(255, 255, 255, 0.5);
  border-right: 1px dashed rgba(255, 255, 255, 0.5);
  border-radius: 2px;
}

.notice p {
  margin-top: 4px;
  font-size: 13px;
  color: var(--muted);
}

:deep(.inline-btn) {
  color: var(--brand);
  font-size: 13px;
  white-space: nowrap;
}

.entries {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}

.entry {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px;
  transition: border-color var(--dur-fast) var(--ease-out);
}

.entry:hover {
  border-color: var(--ink-quiet);
}

.entry-emoji {
  font-size: 24px;
}

.entry-body {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.entry-title {
  font-size: 14px;
  font-weight: 600;
}

.entry-desc {
  font-size: 12px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.entry-arrow {
  margin-left: auto;
  color: var(--brand);
}

.entry.brand {
  background: linear-gradient(135deg, var(--brand-soft), var(--surface));
}
.entry.warm {
  background: linear-gradient(135deg, var(--brand-line-soft), var(--surface));
}
.entry.soft {
  background: linear-gradient(135deg, var(--surface-soft), var(--surface));
}

.pref {
  margin-bottom: 18px;
}

.stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin: 12px 0;
}

.stat {
  background: var(--surface-soft);
  border-radius: var(--radius-md);
  padding: 10px;
  text-align: center;
}

.stat .value {
  display: block;
  font-size: 20px;
  font-weight: 700;
}

.stat .label {
  font-size: 12px;
  color: var(--muted);
}

.top {
  margin-top: 10px;
}

.top .label {
  display: block;
  margin-bottom: 8px;
}

.top .chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.tag {
  display: inline-block;
  font-size: 12px;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  background: var(--brand-soft);
  color: var(--brand);
}

.tag em {
  font-style: normal;
  margin-left: 4px;
  opacity: 0.7;
}

.empty-pref {
  margin-top: 8px;
  font-size: 13px;
  color: var(--muted);
  line-height: 1.7;
}

.block {
  margin-top: 4px;
}

.item {
  position: relative;
  display: flex;
  gap: 12px;
  padding: 12px 64px 12px 12px; /* 右边留出「删除」的位置 */
  margin-bottom: 10px;
}

.thumb {
  width: 76px;
  height: 76px;
  border-radius: var(--radius-md);
  object-fit: cover;
  flex-shrink: 0;
}

.item-body {
  min-width: 0;
  flex: 1;
}

.item-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.name {
  font-size: 14px;
  font-weight: 600;
}

.lock {
  font-size: 11px;
  color: var(--brand-2-deep);
  background: var(--brand-line-soft);
  border-radius: 999px;
  padding: 2px 8px;
}

.text {
  margin-top: 4px;
  font-size: 13px;
  color: var(--ink-soft);
}

@media (max-width: 820px) {
  h1 {
    font-size: 22px;
  }
  .entries {
    grid-template-columns: 1fr;
  }
  .notice {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
