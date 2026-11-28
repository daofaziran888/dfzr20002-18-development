<template>
  <section class="page dispatch-center">
    <header class="page-head">
      <div>
        <h2>现场调度中心</h2>
        <p class="page-desc">
          按布展场次下载到场核销清单，门岗凭当前有效清单验放；入口改期会换版，旧表失效但仍可追溯。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="refresh-dispatch" type="button" @click="refreshAll">
          刷新现场
        </button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>

    <form class="filter-bar" @submit.prevent="refreshAll">
      <label class="filter-item">
        <span>布展场次</span>
        <select v-model="sessionNo" data-testid="session-select">
          <option value="SESS-0001">SESS-0001 东门上午场</option>
          <option value="SESS-0002">SESS-0002 东门下午场</option>
        </select>
      </label>
      <label class="filter-item">
        <span>核销时刻</span>
        <input v-model="checkAt" data-testid="check-at" placeholder="HH:MM，如 10:05" />
      </label>
      <button class="btn" data-testid="query-status" type="submit">查询现场</button>
    </form>

    <!-- 当前清单 -->
    <section v-if="manifest" class="dispatch-card" data-testid="manifest-card">
      <div class="card-head">
        <h3>到场核销清单</h3>
        <span class="badge" :class="manifest.是否当前有效 ? 'badge-ok' : 'badge-warn'">
          {{ manifest.清单状态 }} · {{ manifest.清单版本 }}
        </span>
      </div>
      <dl class="meta-grid">
        <div><dt>清单编号</dt><dd>{{ manifest.清单编号 }}</dd></div>
        <div><dt>布展场次</dt><dd>{{ manifest.场次编号 }} {{ manifest.场次名称 }}</dd></div>
        <div><dt>入口</dt><dd>{{ manifest.入口 }}</dd></div>
        <div><dt>展期</dt><dd data-testid="manifest-period">{{ manifest.展期 }}</dd></div>
        <div><dt>布展窗口</dt><dd data-testid="manifest-window">{{ manifest.布展窗口 }}</dd></div>
        <div><dt>可入场运输单</dt><dd data-testid="manifest-codes">{{ manifest.可入场运输单.join('、') }}</dd></div>
      </dl>
      <table class="data-table">
        <thead>
          <tr><th>车次</th><th>车牌号</th><th>展品</th><th>预约时段</th><th>可入场时刻</th><th>入场状态</th></tr>
        </thead>
        <tbody>
          <tr v-for="vehicle in manifest.车辆" :key="vehicle.车次编号">
            <td>{{ vehicle.车次编号 }}</td>
            <td>{{ vehicle.车牌号 }}</td>
            <td>{{ vehicle.展品名称 }}</td>
            <td>{{ vehicle.预约时段 }}</td>
            <td>{{ vehicle.可入场时刻 }}</td>
            <td>
              <span :class="vehicle.入场状态 === '推迟' ? 'text-danger' : 'text-success'">
                {{ vehicle.入场状态 }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
      <div class="card-actions">
        <button class="btn primary" data-testid="download-current" type="button" @click="download(manifest.清单版本)">
          下载 {{ manifest.清单版本 }} 清单
        </button>
        <button
          v-for="brief in status?.清单版本列表.filter((item) => !item.是否当前有效)"
          :key="brief.清单编号"
          class="btn ghost"
          type="button"
          @click="download(brief.清单版本)"
        >
          回溯下载 {{ brief.清单版本 }}
        </button>
      </div>
    </section>

    <!-- 入口改期 -->
    <section class="dispatch-card">
      <div class="card-head"><h3>入口开通改期</h3></div>
      <p class="hint">改期会替代当前清单并生成新版本，旧版本立刻失效，但保留用于追溯。</p>
      <div class="inline-form">
        <label class="filter-item">
          <span>新的开通时刻</span>
          <input v-model="newOpenStart" data-testid="new-open" placeholder="HH:MM，如 10:00" />
        </label>
        <button class="btn primary" data-testid="reschedule" type="button" :disabled="busy" @click="reschedule">
          改期并换版
        </button>
      </div>
      <p v-if="rescheduleNote" class="result-note" data-testid="reschedule-note">{{ rescheduleNote }}</p>
    </section>

    <!-- 门岗验放 -->
    <section class="dispatch-card">
      <div class="card-head"><h3>门岗到场核销</h3></div>
      <div class="inline-form">
        <label class="filter-item">
          <span>车次编号</span>
          <input v-model="verifyVehicle" data-testid="verify-vehicle" placeholder="如 VEH-0001" />
        </label>
        <label class="filter-item">
          <span>所持清单版本</span>
          <input v-model="verifyVersion" data-testid="verify-version" placeholder="留空=当前版本" />
        </label>
        <button class="btn primary" data-testid="verify-submit" type="button" :disabled="busy" @click="verify">
          验放
        </button>
      </div>
      <div v-if="verifyResult" class="result-box" :class="verifyResult.ok ? 'result-ok' : 'result-warn'" data-testid="verify-result">
        <p>
          <strong>{{ verifyResult.ok ? (verifyResult.duplicate ? '重复报到' : '放行成功') : '不予放行' }}</strong>
          —— {{ verifyResult.ok ? verifyResult.message : verifyResult.reason }}
        </p>
        <p v-if="verifyResult.counted !== undefined" class="hint">
          本次计次：{{ verifyResult.counted }}；该车该场累计唯一计次：{{ verifyResult.unique_count ?? '—' }}
        </p>
        <dl v-if="verifyResult.receipt" class="meta-grid">
          <div><dt>回执编号</dt><dd>{{ verifyResult.receipt.回执编号 }}</dd></div>
          <div><dt>关联清单</dt><dd>{{ verifyResult.receipt.清单编号 }} {{ verifyResult.receipt.清单版本 }}</dd></div>
          <div><dt>核销时刻</dt><dd>{{ verifyResult.receipt.核销时刻 }}</dd></div>
          <div><dt>入场章</dt><dd data-testid="verify-stamp">{{ verifyResult.receipt.入场章 }}</dd></div>
        </dl>
      </div>
    </section>

    <!-- 现场状态 -->
    <template v-if="status">
      <div class="stat-row">
        <article class="stat-card"><span class="stat-label">清单车次</span><strong class="stat-value">{{ status.统计.清单车次 }}</strong></article>
        <article class="stat-card"><span class="stat-label">有效凭据</span><strong class="stat-value">{{ status.统计.有效凭据 }}</strong></article>
        <article class="stat-card"><span class="stat-label">推迟车次</span><strong class="stat-value">{{ status.统计.推迟车次 }}</strong></article>
        <article class="stat-card"><span class="stat-label">已盖入场章</span><strong class="stat-value">{{ status.统计.已盖入场章 }}</strong></article>
      </div>

      <section class="dispatch-card">
        <div class="card-head"><h3>此刻仍有效的到场凭据（{{ status.核销时刻 }}）</h3></div>
        <table class="data-table" data-testid="credential-table">
          <thead><tr><th>车次</th><th>车牌号</th><th>展品</th><th>可入场时刻</th><th>凭据状态</th><th>回执</th></tr></thead>
          <tbody>
            <tr v-for="row in status.有效凭据" :key="row.车次编号">
              <td>{{ row.车次编号 }}</td>
              <td>{{ row.车牌号 }}</td>
              <td>{{ row.展品名称 }}</td>
              <td>{{ row.可入场时刻 }}</td>
              <td>{{ row.凭据状态 }}</td>
              <td>{{ row.回执 ? `${row.回执.回执编号}（${row.回执.清单版本}）` : '—' }}</td>
            </tr>
            <tr v-if="!status.有效凭据.length">
              <td colspan="6" class="empty-state">此刻没有有效到场凭据</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section class="dispatch-card">
        <div class="card-head"><h3>推迟的车次</h3></div>
        <ul class="plain-list" data-testid="delayed-list">
          <li v-for="item in status.推迟车次" :key="item.车次编号">
            {{ item.车次编号 }} {{ item.展品名称 }}：原预约 {{ item.原预约时段 }} → 推迟至 {{ item.推迟至 }}
          </li>
          <li v-if="!status.推迟车次.length" class="hint">没有推迟车次</li>
        </ul>
      </section>

      <section class="dispatch-card">
        <div class="card-head"><h3>此前盖过的入场章</h3></div>
        <ul class="plain-list" data-testid="stamp-list">
          <li v-for="stamp in status.此前入场章" :key="stamp.回执编号">
            {{ stamp.入场章 }}（{{ stamp.回执编号 }}，清单 {{ stamp.清单版本 }}）
          </li>
          <li v-if="!status.此前入场章.length" class="hint">还没有盖过入场章</li>
        </ul>
      </section>

      <section class="dispatch-card">
        <div class="card-head"><h3>清单版本</h3></div>
        <table class="data-table">
          <thead><tr><th>清单编号</th><th>版本</th><th>状态</th><th>布展窗口</th><th>生成时刻</th></tr></thead>
          <tbody>
            <tr v-for="brief in status.清单版本列表" :key="brief.清单编号" :data-testid="`version-${brief.清单版本}`">
              <td>{{ brief.清单编号 }}</td>
              <td>{{ brief.清单版本 }}</td>
              <td>{{ brief.清单状态 }}</td>
              <td>{{ brief.布展窗口 }}</td>
              <td>{{ brief.生成时刻 }}</td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'

import {
  downloadManifest,
  fetchManifest,
  fetchSessionStatus,
  rescheduleSession,
  submitAdmission,
} from '@/api/dispatch-client'
import type {
  AdmissionResult,
  DispatchManifest,
  DispatchSessionStatus,
} from '@/data/dispatch-types'

const sessionNo = ref('SESS-0001')
const checkAt = ref('10:05')
const manifest = ref<DispatchManifest | null>(null)
const status = ref<DispatchSessionStatus | null>(null)
const newOpenStart = ref('10:00')
const verifyVehicle = ref('VEH-0001')
const verifyVersion = ref('')
const verifyResult = ref<AdmissionResult | null>(null)
const rescheduleNote = ref('')
const errorMessage = ref('')
const busy = ref(false)

async function refreshAll() {
  errorMessage.value = ''
  try {
    manifest.value = await fetchManifest(sessionNo.value)
    status.value = await fetchSessionStatus(sessionNo.value, checkAt.value || undefined)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '现场数据读取失败'
  }
}

async function download(version: string) {
  errorMessage.value = ''
  try {
    await downloadManifest(sessionNo.value, version)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '清单下载失败'
  }
}

async function reschedule() {
  busy.value = true
  errorMessage.value = ''
  rescheduleNote.value = ''
  try {
    const result = await rescheduleSession(sessionNo.value, newOpenStart.value)
    if (!result.ok) throw new Error(result.reason)
    rescheduleNote.value = result.reason
    await refreshAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '改期失败'
  } finally {
    busy.value = false
  }
}

async function verify() {
  busy.value = true
  errorMessage.value = ''
  try {
    verifyResult.value = await submitAdmission({
      session_no: sessionNo.value,
      vehicle_no: verifyVehicle.value.trim(),
      version: verifyVersion.value.trim() || undefined,
      at: checkAt.value.trim() || undefined,
      operator: '门岗',
    })
    await refreshAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '验放失败'
  } finally {
    busy.value = false
  }
}

watch(sessionNo, refreshAll)
onMounted(refreshAll)
</script>

<style scoped>
.dispatch-card {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
}
.card-head {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 12px;
}
.card-head h3 { margin: 0; font-size: 15px; }
.card-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
.meta-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 8px 16px; margin: 0 0 12px;
}
.meta-grid dt { font-size: 12px; color: var(--muted); }
.meta-grid dd { margin: 2px 0 0; font-size: 13px; }
.badge { font-size: 12px; padding: 2px 8px; border-radius: 10px; }
.badge-ok { background: #f6ffed; color: #389e0d; }
.badge-warn { background: #fff7e6; color: #d46b08; }
.inline-form { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; }
.hint { color: var(--muted); font-size: 12px; }
.plain-list { margin: 0; padding-left: 18px; font-size: 13px; line-height: 1.9; }
.result-box { margin-top: 12px; padding: 12px; border-radius: 6px; font-size: 13px; }
.result-ok { background: #f6ffed; border: 1px solid #b7eb8f; }
.result-warn { background: #fff1f0; border: 1px solid #ffa39e; }
.result-note { margin-top: 8px; color: #389e0d; font-size: 13px; }
.text-success { color: #389e0d; }
.text-danger { color: #cf1322; }
.filter-item select,
.filter-item input {
  border: 1px solid var(--border); border-radius: 6px; padding: 6px 10px; font-size: 13px;
}
</style>
