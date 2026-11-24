<script setup>
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { bindStudent, isVerified, login, register, ui } from '@/stores/app'
import { toast } from '@/composables/useToast'
import UField from '@/ui/UField.vue'
import UButton from '@/ui/UButton.vue'

const route = useRoute()
const router = useRouter()

// login | register | verify
const step = ref('login')
const tab = ref('login')
const busy = ref(false)

const form = ref({
  username: '',
  password: '',
  name: '',
  college: '',
  studentId: '',
})

const redirect = computed(() => route.query.redirect || '/')

const title = computed(() => {
  if (step.value === 'verify') return '完成学号核验'
  return tab.value === 'login' ? '登录' : '注册'
})

function switchTab(next) {
  tab.value = next
  step.value = next
  busy.value = false
}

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
      const res = await register({
        username: form.value.username.trim(),
        password: form.value.password,
        name: form.value.name.trim(),
        college: form.value.college.trim(),
        student_id: form.value.studentId.trim(),
      })
      if (!res.ok) {
        // 账号已存在：多半是刚才点过「注册」其实成功了（响应丢包时很容易误判），
        // 直接帮你切到登录页并填好账号，省得反复试。
        if (/注册/.test(String(res.message || ''))) {
          tab.value = 'login'
          step.value = 'login'
          toast('这个账号已注册，已帮你切到登录，直接输密码即可')
          return
        }
        if (res.code === 'NETWORK' || res.code === 'TIMEOUT') {
          toast('连不上后端（免费实例可能正在冷启动）。如果你刚才点过注册，先去登录试试，别重复注册')
          return
        }
        return toast(res.message)
      }
      toast('注册成功，接着完成学号核验')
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
    toast(
      err?.message
        ? `出错了：${err.message}`
        : '出错了：页面脚本异常，按 F12 看 Console',
    )
  } finally {
    busy.value = false
  }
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
      <p class="kicker">校园账号</p>
      <h1>{{ title }}</h1>

      <!-- 登录 / 注册 切换 -->
      <div v-if="step !== 'verify'" class="tabs">
        <button class="chip" :class="{ active: tab === 'login' }" @click="switchTab('login')">登录</button>
        <button class="chip" :class="{ active: tab === 'register' }" @click="switchTab('register')">注册</button>
      </div>

      <template v-if="step === 'verify' && isVerified">
        <p class="hint">
          你已经完成学号核验（学号 {{ ui.user?.studentId }}），可以直接去个人板块了。
        </p>
        <UButton type="primary" block @click="router.replace('/personal')">
          去个人板块
        </UButton>
      </template>

      <p v-else-if="step === 'verify'" class="hint">
        为了挡住商家打广告，发布内容前必须核验学号、姓名、学院三项与学籍数据一致。
        你现在登录的是
        <b>{{ ui.user?.username || '—' }}</b>
        ，核验通过后才能发打卡、发起投票。
      </p>

      <div v-if="!(step === 'verify' && isVerified)" class="fields">
        <template v-if="step === 'login'">
          <UField v-model="form.username" placeholder="账号" />
          <UField v-model="form.password" placeholder="密码" />
        </template>

        <template v-else-if="step === 'register'">
          <UField v-model="form.username" placeholder="账号（至少 3 位）" />
          <UField v-model="form.password" placeholder="密码（至少 6 位）" />
          <UField v-model="form.name" placeholder="姓名" />
          <UField v-model="form.college" placeholder="学院" />
        </template>

        <template v-else>
          <UField v-model="form.studentId" placeholder="学号，如 20230001" />
          <UField v-model="form.name" placeholder="姓名" />
          <UField v-model="form.college" placeholder="学院，如 计算机学院" />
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

      <div class="foot">
        <button v-if="step === 'register'" class="link" @click="switchTab('login')">已有账号？去登录</button>
        <button v-else-if="step === 'login'" class="link" @click="switchTab('register')">没有账号？去注册</button>

        <button class="link" @click="fillDemo">填入管理员账号（admin）</button>
      </div>

      <p class="hint small">
        账号由管理员在后台创建；学生用真实学号注册后，需完成学号/姓名/学院核验才能发布内容。
      </p>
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

.kicker {
  display: inline-flex;
  font-family: var(--font-hand);
  font-size: 13px;
  letter-spacing: 0.08em;
  color: var(--brand);
  font-weight: 700;
  margin-bottom: 8px;
}

h1 {
  font-size: 24px;
  margin-bottom: 16px;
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
