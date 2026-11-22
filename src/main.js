import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles/global.css'
import { warmup } from './api/client'

createApp(App).use(router).mount('#app')

// 免费实例会休眠，进站先把后端叫醒，省得第一次点「摇一摇」等半天
warmup()
