<script setup>
import { useIsMobile } from '@/composables/useIsMobile'

const model = defineModel({ type: String, default: '' })
defineProps({
  placeholder: { type: String, default: '' },
  textarea: Boolean,
  // 允许传 password 等类型；textarea 优先
  type: { type: String, default: 'text' },
  rows: { type: Number, default: 3 },
  maxlength: { type: Number, default: 200 },
})

const isMobile = useIsMobile()
</script>

<template>
  <van-field
    v-if="isMobile"
    v-model="model"
    :type="textarea ? 'textarea' : type"
    :rows="rows"
    :placeholder="placeholder"
    :maxlength="maxlength"
    class="u-field u-field--mobile"
  >
    <!-- 右侧附加按钮（比如密码显示/隐藏） -->
    <template v-if="$slots.suffix" #button>
      <slot name="suffix" />
    </template>
  </van-field>
  <el-input
    v-else
    v-model="model"
    :type="textarea ? 'textarea' : type"
    :rows="rows"
    :placeholder="placeholder"
    :maxlength="maxlength"
    resize="none"
    class="u-field"
  >
    <template v-if="$slots.suffix" #suffix>
      <slot name="suffix" />
    </template>
  </el-input>
</template>

<style scoped>
/* Vant 的 field 默认没有边框，单独用时看起来像悬空的文字，这里补一个浅底盒子 */
.u-field--mobile {
  background: var(--surface-soft);
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  margin-bottom: 10px;
  padding: 2px 4px;
}
</style>
