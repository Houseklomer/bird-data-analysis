<script setup>
import { computed, onMounted, ref } from 'vue'
import SummaryTable from './components/SummaryTable.vue'

const birds = ref([])
const loading = ref(true)
const error = ref('')
const updatedAt = ref('')

const columns = [
  { key: 'tracking_points', title: 'GPS 定位记录' },
  { key: 'stopover_events', title: '个体停留事件' },
  { key: 'observations', title: '物种观测记录' },
]

const totals = computed(() => columns.map(({ key }) =>
  birds.value.reduce((sum, bird) => sum + bird[key], 0)
))
const total = computed(() => totals.value.reduce((sum, count) => sum + count, 0))

async function refresh() {
  loading.value = true
  error.value = ''
  try {
    const response = await fetch('/api/summary')
    if (!response.ok) throw new Error('查询失败')
    birds.value = await response.json()
    updatedAt.value = new Date().toLocaleTimeString('zh-CN')
  } catch {
    error.value = birds.value.length
      ? '刷新失败，当前显示上次查询结果。请稍后重试。'
      : '查询失败，请检查服务和数据库连接后重试。'
  } finally {
    loading.value = false
  }
}

onMounted(refresh)
</script>

<template>
  <main>
    <header>
      <div>
        <h1>雁类数据概览</h1>
        <p>按物种统计已入库的记录数，单位为条。</p>
      </div>
      <svg viewBox="0 0 260 92" fill="none" aria-hidden="true">
        <circle cx="189" cy="42" r="31" fill="#f2d6a2"/>
        <path fill="#c6dbd2" d="M0 73Q40 70 78 54T155 59T260 51V74H0Z"/>
        <path fill="#81afa2" d="M37 74Q92 51 142 66T221 62L260 58V74Z"/>
        <path stroke="#81afa2" stroke-width="2" d="M80 80h85m6 0h60m-116 6h90"/>
        <g stroke="#204e45" stroke-width="3" stroke-linecap="round">
          <path d="M82 15q15 0 22 10 8-14 26-17M140 34q10 0 16 8 5-10 18-12"/>
          <path d="M44 36q9 0 13 6 4-8 14-9M198 20q7 0 11 6 4-8 14-9"/>
        </g>
      </svg>
    </header>
    <section>
      <SummaryTable :birds="birds" :columns="columns" :totals="totals" />
    </section>
    <footer>
      <p role="status" :class="{ error }">
        <template v-if="loading">正在查询数据库…</template>
        <template v-else-if="error">{{ error }}</template>
        <template v-else-if="!birds.length">数据库中暂无物种。</template>
        <template v-else>共 {{ total.toLocaleString('zh-CN') }} 条记录 · 更新于 {{ updatedAt }}</template>
      </p>
      <button type="button" :disabled="loading" @click="refresh">刷新数据</button>
    </footer>
    <p>GPS 定位包含缺少坐标的定位尝试。物种观测按 eBird 和 GBIF 各自的记录计数，未跨平台去重。</p>
  </main>
</template>
