<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { deleteCheckin, toggleFavorite, toggleLike } from '@/api'
import { fmtTime } from '@/utils/format'
import { isLoggedIn, loadCheckins } from '@/stores/app'
import { toast } from '@/composables/useToast'
import ReportDialog from '@/components/ReportDialog.vue'

const router = useRouter()
const latest = ref([])
const loading = ref(false)
const reportOpen = ref(false)
const reportTarget = ref(null)

async function remove(c) {
  if (!isLoggedIn.value) return needLogin()
  const yes =
    typeof window !== 'undefined' && window.confirm
      ? window.confirm('删除这条打卡？删了就找不回来了')
      : true
  if (!yes) return
  try {
    await deleteCheckin(c.id)
    const list = await loadCheckins()
    latest.value = list.slice(0, 3)
    toast('打卡已删除')
  } catch (err) {
    toast(err?.message || '删除失败')
  }
}

function cardTitle(c) {
  return (c.title || c.dishName || '').trim() || (c.content || '').trim() || '打卡'
}

function showDesc(c) {
  const text = (c.content || '').trim()
  if (!text) return false
  return text !== (c.title || c.dishName || '').trim()
}

function needLogin() {
  toast('请先登录')
  router.push({ path: '/login', query: { redirect: '/community' } })
}

function openReport(c) {
  if (!isLoggedIn.value) return needLogin()
  reportTarget.value = {
    reportedId: c.userId,
    targetType: 'checkin',
    targetId: c.id,
    title: c.content,
  }
  reportOpen.value = true
}

function onReported(res) {
  if (res?.autoMuted) toast('该用户举报量已达上限，已被自动禁言')
}

async function like(c) {
  if (!isLoggedIn.value) return needLogin()
  try {
    const on = await toggleLike('checkin', c.id)
    c.liked = on
    c.likes = Math.max(0, (c.likes || 0) + (on ? 1 : -1))
  } catch (err) {
    toast(err?.message || '操作失败')
  }
}

async function favorite(c) {
  if (!isLoggedIn.value) return needLogin()
  try {
    const on = await toggleFavorite('checkin', c.id)
    c.favorited = on
    c.favorites = Math.max(0, (c.favorites || 0) + (on ? 1 : -1))
    toast(on ? '已收藏这条打卡' : '已取消收藏')
  } catch (err) {
    toast(err?.message || '操作失败')
  }
}

onMounted(async () => {
  loading.value = true
  try {
    const list = await loadCheckins()
    latest.value = list.slice(0, 3)
  } catch (err) {
    toast(err?.message || '社区内容加载失败')
  } finally {
    loading.value = false
  }
})

const entries = [
  {
    to: '/checkin',
    title: '打卡广场',
    tone: 'brand',
  },
  {
    to: '/vote',
    title: '投票广场',
    tone: 'warm',
  },
]
</script>

<template>
  <div class="page community">
    <section class="head">
      <h1>看看大家都在吃什么</h1>
      <p class="sub">只展示公开打卡</p>
    </section>

    <section class="entries">
      <router-link v-for="e in entries" :key="e.to" :to="e.to" class="entry card" :class="e.tone">
        <span class="entry-body">
          <span class="entry-title">{{ e.title }}</span>
        </span>
        <span class="entry-arrow">→</span>
      </router-link>
    </section>

    <section class="block">
      <div class="section-head">
        <h2>最新打卡</h2>
        <router-link to="/checkin" class="more">全部 →</router-link>
      </div>

      <div v-if="loading" class="card empty">加载中…</div>
      <div v-else-if="!latest.length" class="card empty">
        还没有人公开发布，你可以去当第一个
      </div>

      <article v-for="c in latest" :key="c.id" class="card item">
        <img v-if="c.image" :src="c.image" class="thumb" alt="" />
        <div class="item-body">
          <div class="item-head">
            <span class="item-title">{{ cardTitle(c) }}</span>
            <span class="item-meta">
              <button v-if="c.isMine" class="head-del" @click="remove(c)">删除</button>
              <button v-else class="head-del" @click="openReport(c)">举报</button>
              <span class="muted">{{ fmtTime(c.at) }}</span>
            </span>
          </div>
          <p class="who">@{{ c.user?.username || c.who }}</p>
          <p v-if="showDesc(c)" class="text">{{ c.content }}</p>
          <div class="item-foot">
            <span v-if="c.dishName" class="tag">{{ c.dishName }}</span>
            <button class="act" :class="{ on: c.liked }" @click="like(c)">
              {{ c.liked ? '♥' : '♡' }} {{ c.likes || 0 }}
            </button>
            <button class="act" :class="{ on: c.favorited }" @click="favorite(c)">
              {{ c.favorited ? '★' : '☆' }} {{ c.favorites || 0 }}
            </button>
          </div>
        </div>
      </article>
    </section>

    <ReportDialog
      :open="reportOpen"
      :target="reportTarget"
      @close="reportOpen = false"
      @submitted="onReported"
    />
  </div>
</template>

<style scoped>
.item-meta {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.head-del {
  border: none;
  background: none;
  padding: 0;
  font-size: 12px;
  color: var(--muted);
  cursor: pointer;
  opacity: 0.85;
}

.head-del:hover {
  color: #b4453c;
  text-decoration: underline;
}

.item-title {
  font-size: 15px;
  font-weight: 700;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.who {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--muted);
}

.item-foot {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 8px;
}

.act {
  border: none;
  background: none;
  padding: 2px 0;
  font-size: 13px;
  color: var(--muted);
  cursor: pointer;
}

.act.on {
  color: var(--brand-2-deep);
  font-weight: 600;
}

.act:hover {
  color: var(--brand);
}

.report-link {
  margin-left: auto;
  border: none;
  background: none;
  padding: 2px 0;
  font-size: 12px;
  color: var(--muted);
  opacity: 0.85;
  cursor: pointer;
}

.report-link:hover {
  color: var(--brand);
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

.entries {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}

.entry {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 18px 16px 16px;
  transition: transform 0.18s ease, box-shadow 0.18s ease, border-color var(--dur-fast) var(--ease-out);
}

.entry::before {
  content: '';
  position: absolute;
  top: -7px;
  left: 24px;
  width: 52px;
  height: 13px;
  transform: rotate(3deg);
  background: color-mix(in srgb, var(--leaf) 45%, transparent);
  border-left: 1px dashed rgba(255, 255, 255, 0.5);
  border-right: 1px dashed rgba(255, 255, 255, 0.5);
  border-radius: 2px;
}

.entry:nth-child(odd) {
  transform: rotate(0.9deg);
}

.entry:nth-child(even) {
  transform: rotate(-1deg);
}

.entry:hover {
  border-color: var(--ink-quiet);
}

.entry-emoji {
  font-size: 26px;
}

.entry-body {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.entry-title {
  font-size: 15px;
  font-weight: 600;
}

.entry-desc {
  font-size: 12px;
  color: var(--muted);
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

.more {
  font-size: 12px;
  color: var(--brand);
}

.item {
  display: flex;
  gap: 12px;
  padding: 12px;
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
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
}

.who {
  font-weight: 600;
}

.text {
  margin-top: 6px;
  font-size: 13px;
  color: var(--ink-soft);
}

.tag {
  display: inline-block;
  margin-top: 8px;
  font-size: 12px;
  padding: 3px 9px;
  border-radius: var(--radius-sm);
  background: var(--brand-soft);
  color: var(--brand);
}

@media (max-width: 820px) {
  h1 {
    font-size: 22px;
  }
  .entries {
    grid-template-columns: 1fr;
  }
}
</style>
