<template>
  <section class="swap-panel" data-testid="displacement-swap-panel">
    <div class="swap-panel-head">
      <div>
        <h3>测点换机受理表联动 · 读数设备有效性核验</h3>
        <p>位移读数入账前，先按测点换机受理表确认本笔读数在什么设备上有效；旧设备迟报与新设备采集在换机批次工作台分账。</p>
      </div>
      <RouterLink class="btn primary" to="/replacement?tab=attribution" data-testid="goto-replacement">
        打开换机批次工作台
      </RouterLink>
    </div>
    <form class="swap-form" @submit.prevent="judge">
      <label>测点编号
        <input v-model="point" data-testid="swap-panel-point" placeholder="如 CD-601" />
      </label>
      <label>读数设备
        <input v-model="device" data-testid="swap-panel-device" placeholder="如 MD-611（可留空按测点查全量对应）" />
      </label>
      <label>采集时刻
        <input v-model="time" data-testid="swap-panel-time" placeholder="2026-12-04 10:00" />
      </label>
      <button class="btn" data-testid="swap-panel-submit" type="submit">按受理表判定</button>
    </form>
    <div v-if="error" class="error-text" data-testid="swap-panel-error">{{ error }}</div>
    <div v-if="result" class="swap-result" data-testid="swap-panel-result">
      <span>判定时刻 <strong>{{ result.判定时刻 }}</strong></span>
      <span>有效设备：<strong class="valid-device" data-testid="swap-panel-valid">{{ result.valid_device || '见对应表' }}</strong></span>
      <span v-if="result.reported_device" :class="result.reported_device_valid ? 'ok-text' : 'err-text'">
        上报设备 {{ result.reported_device }}：{{ result.reported_device_valid ? '有效' : '时段内已被新机接替' }}
      </span>
      <span v-if="result.correspondence">
        依据 {{ result.correspondence.批次编号 }} / {{ result.correspondence.受理号 }}
        （{{ result.correspondence.旧设备编号 }}→{{ result.correspondence.新设备编号 }} @{{ result.correspondence.生效起始时间 }}）
      </span>
      <p v-if="result.basis" class="swap-basis">{{ result.basis }}</p>
      <ul v-if="result.mappings.length" class="swap-mappings" data-testid="swap-panel-mappings">
        <li v-for="m in result.mappings" :key="m.受理明细ID">
          {{ m.旧设备编号 }} → {{ m.当时有效设备 }}（{{ m.批次编号 }}，{{ m.生效起始时间 }} 生效）
        </li>
      </ul>
    </div>
  </section>
</template>

<script setup lang="ts">
import { ref } from 'vue'

import { replacementApi, type ResolveResult } from '@/api/replacement'

const point = ref('CD-601')
const device = ref('MD-611')
const time = ref('2026-12-04 10:00')
const result = ref<ResolveResult | null>(null)
const error = ref('')

async function judge() {
  error.value = ''
  result.value = null
  try {
    const params: Record<string, string> = {}
    if (point.value.trim()) params.point = point.value.trim()
    if (device.value.trim()) params.device = device.value.trim()
    if (time.value.trim()) params.time = time.value.trim()
    if (!params.point && !params.device) {
      error.value = '请填写测点编号或读数设备编号'
      return
    }
    result.value = await replacementApi.resolve(params)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '受理表判定失败'
  }
}
</script>

<style scoped>
.swap-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-left: 4px solid #175849;
  border-radius: 10px;
  padding: 14px 16px;
  margin: 12px 0;
}
.swap-panel-head { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; flex-wrap: wrap; }
.swap-panel-head h3 { margin: 0 0 4px; font-size: 15px; }
.swap-panel-head p { margin: 0; color: var(--muted); font-size: 12.5px; line-height: 1.6; max-width: 760px; }
.swap-form { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin-top: 12px; }
.swap-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.swap-form input { padding: 8px; border: 1px solid #9eafa4; border-radius: 6px; font: inherit; min-width: 170px; }
.swap-result { margin-top: 12px; padding: 10px 12px; background: #f4faf6; border: 1px solid #b7dfc2; border-radius: 8px; display: flex; flex-direction: column; gap: 6px; font-size: 13px; }
.valid-device { font-family: "IBM Plex Mono", monospace;; color: #166534; font-size: 16px; }
.ok-text { color: #15803d; font-weight: 600; }
.err-text { color: #b42318; font-weight: 600; }
.swap-basis { margin: 0; line-height: 1.7; color: #344e40; }
.swap-mappings { margin: 4px 0 0; padding-left: 18px; font-size: 12.5px; line-height: 1.8; color: #344e40; }
</style>
