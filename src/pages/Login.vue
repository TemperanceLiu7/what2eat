<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { bindStudent, isLoggedIn, isVerified, login, register, ui } from '@/stores/app'
import { toast } from '@/composables/useToast'
import { useIsMobile } from '@/composables/useIsMobile'
import UField from '@/ui/UField.vue'
import UButton from '@/ui/UButton.vue'

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()

// login | register | verify
const step = ref('login')
const tab = ref('login')
const busy = ref(false)
// 密码默认不可见，点右侧眼睛切换
const showPassword = ref(false)
// 注册时账号名撞车：留在注册页，给「换个名字 / 直接去登录」两个选择
const dupAccount = ref(false)

const form = ref({
  username: '',
  password: '',
  name: '',
  college: '',
  studentId: '',
})

const redirect = computed(() => route.query.redirect || '/')

// 已登录但还没核验：直接进核验步骤，别让人再输一遍密码
onMounted(() => {
  if (isLoggedIn.value && !isVerified.value) {
    step.value = 'verify'
    tab.value = 'verify'
  }
})

const title = computed(() => {
  if (step.value === 'verify') return '完成学号核验'
  return tab.value === 'login' ? '登录' : '注册'
})

function switchTab(next) {
  tab.value = next
  step.value = next
  busy.value = false
  dupAccount.value = false
}

// 用户开始改账号名就把提示收起来
watch(
  () => form.value.username,
  () => {
    dupAccount.value = false
  },
)

async function submit() {
  if (busy.value) {
    toast('正在处理上一步，请稍等一下')
    return
  }
  busy.value = true
  try {
    if (step.value === 'login') {
      const res = await login({ username: form.value.username.trim(), password: form.value.password })
      if (!res.ok) return toast(res.message)
      toast(res.message || '登录成功')
      return afterAuth()
    }

    if (step.value === 'register') {
      // 注册只要账号 + 密码：姓名/学院是核验时才需要的，核验通过后由后端写回
      const res = await register({
        username: form.value.username.trim(),
        password: form.value.password,
      })
      if (!res.ok) {
        // 账号已存在：多半是刚才点过「注册」其实成功了（响应丢包时很容易误判），
        // 直接帮你切到登录页并填好账号，省得反复试。
        if (/注册/.test(String(res.message || ''))) {
          dupAccount.value = true
          toast('该账号已注册，直接登录或者换个账号名试试')
          return
        }
        if (res.code === 'NETWORK' || res.code === 'TIMEOUT') {
          toast('网络异常，请稍后再试')
          return
        }
        return toast(res.message)
      }
      toast('注册成功，请接着完成学号核验')
      step.value = 'verify'
      return
    }

    // 核验
    const res = await bindStudent({
      studentId: form.value.studentId.trim(),
      name: form.value.name.trim(),
      college: form.value.college.trim(),
    })
    if (!res.ok) return toast(res.message)
    toast(res.message || '核验通过')
    router.replace(redirect.value)
  } catch (err) {
    // 不该发生：接口层已经把错误包成 {ok:false}。真出现说明是本地异常，
    // 把原始信息打出来，别再用「操作失败」糊弄人。
    console.error('[login] 未预期的异常', err)
    toast('出错了（惊恐）')
  } finally {
    busy.value = false
  }
}

function skipVerify() {
  // 不核验也能用个人板块（摇一摇 / 今日吃了啥），先带他进去
  router.replace('/personal')
}

function afterAuth() {
  if (isVerified.value) router.replace(redirect.value)
  else step.value = 'verify'
}

function fillDemo() {
  form.value.username = 'admin'
  form.value.password = 'admin123456'
}
</script>

<template>
  <div class="page login">
    <section class="card panel">
      <h1>{{ title }}</h1>

      <!-- 登录 / 注册 切换 -->
      <div v-if="step !== 'verify'" class="tabs">
        <button class="chip" :class="{ active: tab === 'login' }" @click="switchTab('login')">登录</button>
        <button class="chip" :class="{ active: tab === 'register' }" @click="switchTab('register')">注册</button>
      </div>

      <template v-if="step === 'verify' && isVerified">
        <p class="hint">学号 {{ ui.user?.studentId }} 已核验完成，可以直接去个人板块。</p>
        <UButton type="primary" block @click="router.replace('/personal')">
          去个人板块
        </UButton>
      </template>

      <p v-else-if="step === 'verify'" class="hint">
        {{
          isMobile
            ? '核验通过后即可在社区发帖。'
            : '核验学号、姓名、学院与学籍一致后即在社区可发布内容。'
        }}<br />
        当前账号：<b>{{ ui.user?.username || '—' }}</b>
      </p>

      <div v-if="!(step === 'verify' && isVerified)" class="fields">
        <template v-if="step === 'login'">
          <UField v-model="form.username" placeholder="账号" />
          <UField
            v-model="form.password"
            :type="showPassword ? 'text' : 'password'"
            placeholder="密码"
          >
            <template #suffix>
              <button
                type="button"
                class="pw-toggle"
                :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                @click="showPassword = !showPassword"
              >
                <svg v-if="showPassword" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                  <path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"
                    d="M3 3l18 18M10.6 10.7a2 2 0 002.8 2.8M9.4 5.3A9.7 9.7 0 0112 5c5 0 9 4.5 9 7 0 .9-.7 2.2-2 3.4M6.2 6.9C3.9 8.3 3 10.2 3 12c0 2.5 4 7 9 7 1.6 0 3-.4 4.2-1" />
                </svg>
                <svg v-else viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                  <path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"
                    d="M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6z" />
                  <circle cx="12" cy="12" r="2.6" fill="none" stroke="currentColor" stroke-width="1.8" />
                </svg>
              </button>
            </template>
          </UField>
        </template>

        <template v-else-if="step === 'register'">
          <UField v-model="form.username" placeholder="账号（至少 3 位）" />
          <UField
            v-model="form.password"
            :type="showPassword ? 'text' : 'password'"
            placeholder="密码（至少 6 位）"
          >
            <template #suffix>
              <button
                type="button"
                class="pw-toggle"
                :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                @click="showPassword = !showPassword"
              >
                <svg v-if="showPassword" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                  <path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"
                    d="M3 3l18 18M10.6 10.7a2 2 0 002.8 2.8M9.4 5.3A9.7 9.7 0 0112 5c5 0 9 4.5 9 7 0 .9-.7 2.2-2 3.4M6.2 6.9C3.9 8.3 3 10.2 3 12c0 2.5 4 7 9 7 1.6 0 3-.4 4.2-1" />
                </svg>
                <svg v-else viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                  <path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"
                    d="M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6z" />
                  <circle cx="12" cy="12" r="2.6" fill="none" stroke="currentColor" stroke-width="1.8" />
                </svg>
              </button>
            </template>
          </UField>
        </template>

        <template v-else>
          <UField v-model="form.studentId" placeholder="学号" />
          <UField v-model="form.name" placeholder="姓名" />
          <UField v-model="form.college" placeholder="学院" />
        </template>
      </div>

      <UButton
        v-if="!(step === 'verify' && isVerified)"
        type="primary"
        block
        :loading="busy"
        @click="submit"
      >
        {{ step === 'login' ? '登录' : step === 'register' ? '注册' : '提交核验' }}
      </UButton>

      <p v-if="dupAccount" class="dup-hint">这个账号名已经有人用了，换一个试试</p>

      <div class="foot">
        <button v-if="step === 'register'" class="link" @click="switchTab('login')">已有账号？去登录</button>
        <button v-else-if="step === 'login'" class="link" @click="switchTab('register')">没有账号？去注册</button>
        <button v-else class="link" @click="skipVerify">现在不用发帖？稍后核验</button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.login {
  display: flex;
  justify-content: center;
  padding-top: 6vh;
}

.panel {
  width: min(420px, 100%);
  padding: 28px;
}

h1 {
  font-size: 24px;
  margin-bottom: 16px;
}

/* 账号名撞车的提示：淡黄底，不打断操作 */
.dup-hint {
  margin: 12px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: #fdf7ec;
  color: #8a6a2f;
  font-size: 12px;
  line-height: 1.6;
  text-align: center;
}

/* 密码右侧的眼睛按钮：贴边、无底、只留图标 */
.pw-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: none;
  background: none;
  padding: 0;
  color: var(--muted);
  cursor: pointer;
  border-radius: 6px;
}

.pw-toggle:hover {
  color: var(--ink);
}

.pw-toggle:focus-visible {
  outline: 2px solid var(--brand-line);
  outline-offset: 2px;
}

.tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
}

.fields {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 16px;
}

.hint {
  font-size: 13px;
  line-height: 1.7;
  color: var(--muted);
  margin-bottom: 16px;
}

.hint.small {
  margin: 14px 0 0;
  font-size: 12px;
}

.foot {
  margin-top: 16px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  align-items: center;
}

.link {
  border: none;
  background: none;
  padding: 0;
  color: var(--brand);
  font-size: 13px;
}

.link:hover {
  text-decoration: underline;
}

@media (max-width: 820px) {
  .login {
    padding-top: 12px;
  }
  .panel {
    padding: 20px;
  }
}
</style>
