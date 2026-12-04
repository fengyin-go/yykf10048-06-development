<template>
  <section class="page" data-module="startup-voucher">
    <header class="page-head">
      <div>
        <h2>启动凭证</h2>
        <p class="page-desc">
          依赖检查把核验结论以启动凭证交给定时任务：凭证记录实际采用的前置轮次，
          前置在超时阈值内未补齐则终止启动；执行结果回写依赖待办，值班员可对未启动轮次补算。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="refresh-all" type="button" @click="reloadAll">刷新数据</button>
      </div>
    </header>

    <p v-if="message" class="banner" :class="messageKind" role="status" data-testid="banner">
      {{ message }}
    </p>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">启动凭证总数</span>
        <strong class="stat-value">{{ vouchers.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">等待中凭证</span>
        <strong class="stat-value">{{ countByStatus('等待中') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已超时终止</span>
        <strong class="stat-value warn">{{ countByStatus('已超时') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已执行轮次</span>
        <strong class="stat-value ok">{{ countByStatus('已执行') }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待回写/补算待办</span>
        <strong class="stat-value warn">{{ todos.filter((t) => t.状态 === '待回写').length }}</strong>
      </article>
    </div>

    <!-- 前置轮次登记 -->
    <section class="panel">
      <h3>① 前置任务轮次（日结补算结果）</h3>
      <form class="inline-form" @submit.prevent="submitRound">
        <label>
          <span>检查名称</span>
          <select v-model="roundForm.检查名称" data-testid="round-check" required>
            <option value="" disabled>请选择</option>
            <option v-for="item in checks" :key="item.id" :value="String(item.检查名称)">
              {{ item.检查名称 }}
            </option>
          </select>
        </label>
        <label>
          <span>前置任务</span>
          <input v-model="roundForm.前置任务" data-testid="round-prerequisite" placeholder="如 日结B" required />
        </label>
        <label>
          <span>轮次</span>
          <input v-model="roundForm.轮次" data-testid="round-label" placeholder="如 R1 / R2" required />
        </label>
        <label>
          <span>调度周期</span>
          <input v-model="roundForm.调度周期" data-testid="round-cycle" placeholder="如 2026-12-04" />
        </label>
        <label>
          <span>补报时间</span>
          <input v-model="roundForm.补报时间" data-testid="round-report-at" placeholder="HH:MM:SS" required />
        </label>
        <button class="btn primary" data-testid="round-submit" type="submit">登记轮次</button>
      </form>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>检查名称</th><th>前置任务</th><th>轮次</th><th>调度周期</th>
              <th>运行时间</th><th>补报时间</th><th>结果</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rounds" :key="row.id" data-testid="round-row">
              <td>{{ row.检查名称 }}</td>
              <td>{{ row.前置任务 }}</td>
              <td>{{ row.轮次 }}</td>
              <td>{{ row.调度周期 || '—' }}</td>
              <td>{{ row.运行时间 || '—' }}</td>
              <td>{{ row.补报时间 }}</td>
              <td>{{ row.结果 }}</td>
            </tr>
            <tr v-if="!rounds.length">
              <td colspan="7" class="empty-state">暂无前置轮次，先在上方登记</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 启动凭证办理 -->
    <section class="panel">
      <h3>② 启动凭证办理与定时任务启动</h3>
      <form class="inline-form" @submit.prevent="submitVoucher">
        <label>
          <span>检查名称</span>
          <select v-model="voucherForm.检查名称" data-testid="voucher-check" required>
            <option value="" disabled>请选择</option>
            <option v-for="item in checks" :key="item.id" :value="String(item.检查名称)">
              {{ item.检查名称 }}
            </option>
          </select>
        </label>
        <label>
          <span>定时任务</span>
          <select v-model="voucherForm.定时任务" data-testid="voucher-task">
            <option value="">不指定</option>
            <option v-for="item in tasks" :key="item.id" :value="String(item.任务名称)">
              {{ item.任务名称 }}
            </option>
          </select>
        </label>
        <label>
          <span>预定时刻</span>
          <input v-model="voucherForm.预定时刻" data-testid="voucher-plan" placeholder="如 09:00" required />
        </label>
        <label>
          <span>办理时刻</span>
          <input v-model="voucherForm.当前时刻" data-testid="voucher-now" placeholder="默认预定时刻" />
        </label>
        <button class="btn primary" data-testid="voucher-submit" type="submit">领取启动凭证</button>
      </form>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>凭证编号</th><th>检查名称</th><th>定时任务</th><th>预定时刻</th>
              <th>状态</th><th>实际采用前置轮次</th><th>未就绪前置</th>
              <th>办理/截止/终止</th><th>下游轮次</th><th>模拟当前时刻</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in vouchers" :key="row.id" :data-testid="`voucher-row-${row.id}`" :data-status="row.状态">
              <td>{{ row.凭证编号 }}</td>
              <td>{{ row.检查名称 }}</td>
              <td>{{ row.定时任务 || '—' }}</td>
              <td>{{ row.预定时刻 }}</td>
              <td>
                <span class="status-pill" :class="`pill-${row.状态}`">{{ row.状态 }}</span>
                <span v-if="row.重复请求" class="dup-tag">重送</span>
              </td>
              <td>
                <dl v-for="detail in row.前置轮次明细" :key="detail.前置任务" class="round-line">
                  <dt>{{ detail.前置任务 }}</dt>
                  <dd>{{ detail.采用轮次 }}（补报 {{ detail.补报时间 }}）</dd>
                </dl>
                <span v-if="!row.前置轮次明细.length" class="muted">—</span>
              </td>
              <td>{{ row.未就绪前置.length ? row.未就绪前置.join('、') : '—' }}</td>
              <td class="time-cell">
                <div>办理 {{ row.办理时间 }}</div>
                <div>截止 {{ row.超时截止 }}</div>
                <div v-if="row.终止时间" class="warn">终止 {{ row.终止时间 }}</div>
              </td>
              <td>{{ row.下游轮次 || '—' }}</td>
              <td>
                <input v-model="clockOverrides[row.id]" :data-testid="`clock-${row.id}`"
                       class="clock-input" placeholder="HH:MM:SS" />
              </td>
              <td class="row-actions">
                <button v-if="row.状态 === '等待中'" class="link" type="button"
                        :data-testid="`evaluate-${row.id}`" @click="evaluate(row)">
                  重新核验
                </button>
                <button v-if="row.状态 === '可启动'" class="link" type="button"
                        :data-testid="`run-${row.id}`" @click="startTask(row)">
                  凭凭证启动
                </button>
                <span v-if="row.状态 === '已执行'" class="muted">已回写待办</span>
                <span v-if="row.状态 === '已超时'" class="warn">下游不得启动</span>
              </td>
            </tr>
            <tr v-if="!vouchers.length">
              <td colspan="11" class="empty-state">暂无启动凭证</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 依赖待办 -->
    <section class="panel">
      <h3>③ 依赖待办（执行回写 / 值班员补算）</h3>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>凭证编号</th><th>预定时刻</th><th>前置任务</th><th>采用轮次</th>
              <th>状态</th><th>处理说明</th><th>回写时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="todo in todos" :key="todo.id" :data-testid="`todo-row-${todo.id}`">
              <td>{{ todo.凭证编号 }}</td>
              <td>{{ todo.预定时刻 }}</td>
              <td>{{ todo.前置任务 }}</td>
              <td>{{ todo.采用轮次 || '—' }}</td>
              <td><span class="status-pill" :class="`pill-${todo.状态}`">{{ todo.状态 }}</span></td>
              <td>{{ todo.处理说明 || '—' }}</td>
              <td>{{ todo.回写时间 || '—' }}</td>
              <td class="row-actions">
                <button v-if="todo.状态 === '待回写'" class="link" type="button"
                        :data-testid="`recompute-${todo.id}`" @click="recompute(todo)">
                  值班员补算
                </button>
                <span v-else class="muted">已闭环</span>
              </td>
            </tr>
            <tr v-if="!todos.length">
              <td colspan="8" class="empty-state">暂无依赖待办</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import {
  evaluateVoucher,
  issueVoucher,
  listEntries,
  listRounds,
  listTodos,
  listVouchers,
  recomputeTodo,
  registerRound,
  runScheduledTask,
  type RoundRow,
  type TodoRow,
  type VoucherRow,
} from '@/api/backend-service'
import type { ActionResult, EntryRow } from '@/data/types'

const checks = ref<EntryRow[]>([])
const tasks = ref<EntryRow[]>([])
const rounds = ref<RoundRow[]>([])
const vouchers = ref<VoucherRow[]>([])
const todos = ref<TodoRow[]>([])
const clockOverrides = reactive<Record<number, string>>({})
const message = ref('')
const messageKind = ref('ok')

const roundForm = reactive({
  检查名称: '',
  前置任务: '',
  轮次: '',
  调度周期: '',
  补报时间: '',
})
const voucherForm = reactive({
  检查名称: '',
  定时任务: '',
  预定时刻: '',
  当前时刻: '',
})

function notify(text: string, ok = true) {
  message.value = text
  messageKind.value = ok ? 'ok' : 'err'
}

function countByStatus(status: string): number {
  return vouchers.value.filter((row) => row.状态 === status).length
}

function clockFor(row: VoucherRow): string {
  return clockOverrides[row.id] || new Date().toTimeString().slice(0, 8)
}

async function reloadAll() {
  try {
    const [checkPage, taskPage, roundRows, voucherRows, todoRows] = await Promise.all([
      listEntries('dependency'),
      listEntries('schedule'),
      listRounds(),
      listVouchers(),
      listTodos(),
    ])
    checks.value = checkPage.items.filter((row) => !row.记录类型)
    tasks.value = taskPage.items
    rounds.value = roundRows
    vouchers.value = voucherRows
    todos.value = todoRows
  } catch (error) {
    notify(error instanceof Error ? error.message : '数据读取失败', false)
  }
}

async function applyResult(result: ActionResult) {
  notify(result.message, result.ok)
  await reloadAll()
}

async function submitRound() {
  try {
    const result = await registerRound({ ...roundForm })
    await applyResult(result)
    if (result.ok) {
      roundForm.前置任务 = ''
      roundForm.轮次 = ''
      roundForm.补报时间 = ''
    }
  } catch (error) {
    notify(error instanceof Error ? error.message : '轮次登记失败', false)
  }
}

async function submitVoucher() {
  try {
    const result = await issueVoucher({
      检查名称: voucherForm.检查名称,
      预定时刻: voucherForm.预定时刻,
      定时任务: voucherForm.定时任务 || undefined,
      当前时刻: voucherForm.当前时刻 || undefined,
    })
    await applyResult(result)
  } catch (error) {
    notify(error instanceof Error ? error.message : '凭证办理失败', false)
  }
}

async function evaluate(row: VoucherRow) {
  try {
    const result = await evaluateVoucher(row.id, clockFor(row))
    await applyResult(result)
  } catch (error) {
    notify(error instanceof Error ? error.message : '核验失败', false)
  }
}

async function startTask(row: VoucherRow) {
  if (!row.定时任务) {
    notify('该凭证未关联定时任务，无法直接启动', false)
    return
  }
  try {
    const result = await runScheduledTask({
      任务名称: row.定时任务,
      预定时刻: row.预定时刻,
      当前时刻: clockFor(row),
    })
    await applyResult(result)
  } catch (error) {
    notify(error instanceof Error ? error.message : '任务启动失败', false)
  }
}

async function recompute(todo: TodoRow) {
  try {
    const result = await recomputeTodo(todo.id, '值班员对未启动轮次补算')
    await applyResult(result)
  } catch (error) {
    notify(error instanceof Error ? error.message : '补算失败', false)
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px 16px;
  margin-bottom: 16px;
}
.panel h3 {
  margin: 0 0 12px;
  font-size: 15px;
}
.inline-form {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-end;
  margin-bottom: 12px;
}
.inline-form label span {
  display: block;
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 4px;
}
.inline-form input,
.inline-form select {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 7px 8px;
  min-width: 130px;
}
.banner {
  border-radius: 6px;
  padding: 8px 12px;
  font-size: 13px;
  margin: 8px 0;
}
.banner.ok {
  background: #ecfdf3;
  border: 1px solid #abefc6;
  color: #067647;
}
.banner.err {
  background: #fef3f2;
  border: 1px solid #fda29b;
  color: #b42318;
}
.status-pill {
  display: inline-block;
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
  white-space: nowrap;
}
.pill-可启动,
.pill-已执行,
.pill-已回写,
.pill-已补算 {
  background: #ecfdf3;
  color: #067647;
}
.pill-等待中,
.pill-待回写 {
  background: #fffaeb;
  color: #b54708;
}
.pill-已超时 {
  background: #fef3f2;
  color: #b42318;
}
.dup-tag {
  margin-left: 6px;
  font-size: 11px;
  color: var(--muted);
}
.round-line {
  margin: 0 0 4px;
  font-size: 12px;
}
.round-line dt {
  color: var(--muted);
}
.round-line dd {
  margin: 0;
}
.time-cell {
  font-size: 12px;
  line-height: 1.6;
}
.clock-input {
  width: 96px;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 5px 6px;
}
.warn {
  color: #b42318;
}
.ok {
  color: #067647;
}
.muted {
  color: var(--muted);
  font-size: 12px;
}
</style>
