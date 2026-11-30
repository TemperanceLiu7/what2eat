<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { addCheckin, deleteCheckin, toggleFavorite, toggleLike } from '@/api'
import { isLoggedIn, isMuted, isVerified, loadCheckins, mutedUntilText, ui } from '@/stores/app'
import { fmtTime } from '@/utils/format'
import { readImage } from '@/utils/image'
import { toast } from '@/composables/useToast'
import UField from '@/ui/UField.vue'
import UButton from '@/ui/UButton.vue'
import ReportDialog from '@/components/ReportDialog.vue'

const router = useRouter()

// 时间线过滤器：全部 / 我的 / 我赞过的 / 我收藏的
const filters = [
  { key: 'all', label: '全部' },
  { key: 'mine', label: '我的' },
  { key: 'liked', label: '我的点赞' },
  { key: 'favorited', label: '我的收藏' },
]
const activeFilter = ref('all')

const title = ref('')
const content = ref('')
const image = ref('')
const dishName = ref('')
const busy = ref(false)
const listLoading = ref(false)

const reportOpen = ref(false)
const reportTarget = ref(null)

function openReport(c) {
  if (!isLoggedIn.value) {
    toast('请先登录')
    router.push({ path: '/login', query: { redirect: '/checkin' } })
    return
  }
  reportTarget.value = {
    reportedId: c.userId,
    targetType: 'checkin',
    targetId: c.id,
    title: c.content,
  }
  reportOpen.value = true
}

/** 卡片第一行：标题优先，其次菜名，兜底用描述 */
function cardTitle(c) {
  return (c.title || c.dishName || '').trim() || (c.content || '').trim() || '打卡'
}

/** 描述为空、或与标题/菜名重复就不显示 */
function showDesc(c) {
  const text = (c.content || '').trim()
  if (!text) return false
  const head = (c.title || c.dishName || '').trim()
  return text !== head
}

function needLogin() {
  toast('请先登录')
  router.push({ path: '/login', query: { redirect: '/checkin' } })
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

async function remove(c) {
  if (!isLoggedIn.value) return needLogin()
  const yes = typeof window !== 'undefined' && window.confirm
    ? window.confirm('删除这条打卡？删了就找不回来了')
    : true
  if (!yes) return
  try {
    await deleteCheckin(c.id)
    await loadList()
    toast('打卡已删除')
  } catch (err) {
    toast(err?.message || '删除失败')
  }
}

function onReported(res) {
  if (res?.autoMuted) toast('该用户举报量已达上限，已被自动禁言')
}

const verified = computed(() => isVerified.value)
const canSubmit = computed(
  () => verified.value && (title.value.trim() || content.value.trim()) && !busy.value,
)

// 从最近摇到的菜里挑一个做关联，比下拉框更快（纯本地 UI 状态）
const quick = computed(() => ui.eaten.slice(0, 4))

function filterParams(key) {
  if (key === 'mine') return { scope: 'mine' }
  if (key === 'liked') return { liked: 1 }
  if (key === 'favorited') return { favorited: 1 }
  return {}
}

async function loadList() {
  listLoading.value = true
  try {
    await loadCheckins(filterParams(activeFilter.value))
    // 旧版后端不认识 liked / favorited 参数，会把全部公开打卡返回，
    // 看起来就像「大家的点赞收藏混在一起」。这里提示一句，别让人误会。
    const first = ui.checkins[0]
    if (activeFilter.value !== 'all' && first && !('likes' in first)) {
      toast('后端版本较旧，这个筛选要等后端更新后才准确')
    }
  } catch (err) {
    toast(err?.message || '打卡列表加载失败')
  } finally {
    listLoading.value = false
  }
}

async function switchFilter(key) {
  if (key !== 'all' && !isLoggedIn.value) {
    toast('请先登录')
    router.push({ path: '/login', query: { redirect: '/checkin' } })
    return
  }
  activeFilter.value = key
  await loadList()
}

onMounted(async () => {
  const q = router.currentRoute.value.query
  if (q.scope === 'mine') activeFilter.value = 'mine'
  else if (q.filter === 'liked') activeFilter.value = 'liked'
  else if (q.filter === 'favorited') activeFilter.value = 'favorited'
  await loadList()
})

async function onFile(e) {
  const file = e.target.files?.[0]
  e.target.value = ''
  if (!file) return
  busy.value = true
  try {
    image.value = await readImage(file)
  } catch {
    toast('图片处理失败，换一张试试')
  } finally {
    busy.value = false
  }
}

async function submit() {
  if (!isLoggedIn.value) {
    toast('请先登录')
    router.push({ path: '/login', query: { redirect: '/checkin' } })
    return
  }

  busy.value = true
  try {
    const res = await addCheckin({
      title: title.value,
      content: content.value,
      image: image.value,
      dishName: dishName.value,
    })
    if (!res.ok) {
      toast(res.message)
      if (res.code === 'UNVERIFIED') {
        // 已经登录了，只是没核验——别往登录页踢，引导去做核验
        toast('请先完成学号核验')
        router.push('/me')
        return
      }
      return
    }
    toast('打卡成功')
    content.value = ''
    title.value = ''
    image.value = ''
    dishName.value = ''
    await loadCheckins()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page checkin">
    <section v-if="isMuted" class="card muted-banner">
      <strong>你当前处于禁言状态</strong>
      <span v-if="mutedUntilText">，解禁时间：{{ mutedUntilText }}</span>
      <p>禁言期间不能发布打卡、发起投票或参与投票。如有异议可以联系管理员复核。</p>
    </section>

    <section class="card compose">
      <div class="section-head">
        <h2>记录今天这一口</h2>
      </div>

      <div class="upload-row">
        <label class="picker">
          <input type="file" accept="image/*" capture="environment" hidden @change="onFile" />
          <img v-if="image" :src="image" alt="打卡照片" />
          <span v-else class="picker-inner">
            <svg class="picker-icon" viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 8.5A1.5 1.5 0 0 1 5.5 7h2.1l1.3-2h6.2l1.3 2h2.1A1.5 1.5 0 0 1 20 8.5V18a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18z" /><circle cx="12" cy="12.8" r="3.2" /></svg>
            <span class="picker-text">拍照 / 选图</span>
          </span>
        </label>

        <div class="upload-side">
          <UField v-model="title" placeholder="标题" />
          <UField v-model="content" textarea :rows="3" placeholder="味道怎么样？" />
        </div>
      </div>

      <div v-if="quick.length" class="quick">
        <span class="quick-label">最近摇到的</span>
        <button
          v-for="d in quick"
          :key="d.id"
          class="chip"
          :class="{ active: dishName === d.name }"
          @click="dishName = dishName === d.name ? '' : d.name"
        >
          {{ d.name }}
        </button>
      </div>

      <div class="compose-foot">
        <span class="muted">
          {{ verified ? `将以 ${ui.user.name}（${ui.user.studentId}）发布` : '发布前需要先完成学号核验' }}
        </span>
        <UButton type="primary" :disabled="!canSubmit" :loading="busy" @click="submit">发布打卡</UButton>
      </div>
    </section>

    <section class="timeline">
      <div class="section-head">
        <h2>打卡时间线</h2>
        <span class="sub">{{ ui.checkins.length }} 条</span>
      </div>

      <div class="filter-bar">
        <button
          v-for="f in filters"
          :key="f.key"
          class="filter-chip"
          :class="{ active: activeFilter === f.key }"
          @click="switchFilter(f.key)"
        >
          {{ f.label }}
        </button>
      </div>

      <div v-if="!ui.checkins.length" class="card empty">
        <template v-if="activeFilter === 'mine'">你还没有发布过打卡</template>
        <template v-else-if="activeFilter === 'liked'">还没有赞过别人的打卡</template>
        <template v-else-if="activeFilter === 'favorited'">还没有收藏打卡，看到喜欢的点一下 ☆</template>
        <template v-else>还没有打卡记录，发第一条吧</template>
      </div>

      <article v-for="c in ui.checkins" :key="c.id" class="card checkin-card">
        <img v-if="c.image" :src="c.image" class="c-img" alt="打卡图片" />
        <div class="c-body">
          <div class="c-head">
            <span class="c-title">{{ cardTitle(c) }}</span>
            <span class="c-meta">
              <button v-if="c.isMine" class="head-del" @click="remove(c)">删除</button>
              <button v-else class="head-del" @click="openReport(c)">举报</button>
              <span class="when">{{ fmtTime(c.at) }}</span>
            </span>
          </div>
          <p class="who">@{{ c.user?.username || c.who }}</p>
          <p v-if="showDesc(c)" class="c-text">{{ c.content }}</p>
          <div class="c-foot">
            <span v-if="c.dishName" class="dish-tag">{{ c.dishName }}</span>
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
.compose {
  margin-bottom: 26px;
}

.upload-row {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.upload-side {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.picker {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 200px;
  height: 148px;
  border-radius: var(--radius-md);
  border: 1px dashed var(--brand-line);
  background: var(--surface-warm);
  overflow: hidden;
  cursor: pointer;
  transition: border-color 0.18s ease;
}

.picker:hover {
  border-color: var(--brand);
}

.picker img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.picker-inner {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  color: var(--brand-2-deep);
}

.picker-icon {
  font-size: 26px;
}

.picker-text {
  font-size: 13px;
}

.quick {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 14px;
}

.quick-label {
  font-size: 12px;
  color: var(--muted);
}

.compose-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
}

.timeline {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.checkin-card {
  display: flex;
  gap: 16px;
  padding: 16px;
}

.c-img {
  width: 132px;
  height: 132px;
  object-fit: cover;
  border-radius: var(--radius-md);
  flex-shrink: 0;
}

.c-body {
  flex: 1;
  min-width: 0;
}

.c-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}

.who {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--muted);
}

.c-meta {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.when {
  font-size: 12px;
  color: var(--muted);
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

.c-title {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.c-text {
  margin-top: 8px;
  font-size: 14px;
  line-height: 1.6;
  color: var(--ink-soft);
}

.dish-tag {
  display: inline-block;
  margin-top: 10px;
  font-size: 12px;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  background: var(--brand-soft);
  color: var(--brand);
}

/* 卡片底部：菜品标签 + 举报入口 */
.c-foot {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
}

.c-foot .dish-tag {
  margin-top: 0;
}

.act {
  border: none;
  background: none;
  padding: 2px 0;
  font-size: 13px;
  color: var(--muted);
  cursor: pointer;
  transition: color 0.15s;
}

.act.on {
  color: var(--brand-2-deep);
  font-weight: 600;
}

.act:hover {
  color: var(--brand);
}

.filter-bar {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.filter-chip {
  border: 1px solid var(--line);
  background: var(--surface);
  color: var(--muted);
  border-radius: 999px;
  padding: 6px 14px;
  font-size: 13px;
  cursor: pointer;
  transition: all 0.15s;
}

.filter-chip.active {
  background: var(--brand);
  border-color: var(--brand);
  color: #fff;
}

.filter-chip:hover {
  color: var(--brand);
}

.filter-chip.active:hover {
  color: #fff;
}

.report-link.danger:hover {
  color: #b4453c;
}

.report-link {
  margin-left: auto;
  border: none;
  background: none;
  padding: 2px 0;
  font-size: 12px;
  color: var(--muted);
  opacity: 0.85;
}

.report-link:hover {
  color: var(--brand);
  text-decoration: underline;
}



@media (max-width: 820px) {
  .upload-row {
    grid-template-columns: 1fr;
  }
  .picker {
    width: 100%;
    height: 120px;
  }
  .compose-foot {
    flex-direction: column;
    align-items: stretch;
    gap: 10px;
    text-align: center;
  }
  .checkin-card {
    padding: 12px;
    gap: 12px;
  }
  .c-img {
    width: 92px;
    height: 92px;
  }
}
</style>
