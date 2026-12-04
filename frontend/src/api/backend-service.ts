import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---------------------------------------------------------------- 启动凭证
export type VoucherRow = {
  id: number
  记录类型: string
  status: string
  凭证编号: string
  检查名称: string
  定时任务: string
  预定时刻: string
  超时阈值: number
  前置任务: string
  采用轮次: Record<string, string>
  前置轮次明细: { 前置任务: string; 采用轮次: string; 调度周期: string; 补报时间: string }[]
  未就绪前置: string[]
  状态: string
  办理时间: string
  超时截止: string
  终止时间: string
  执行时间: string
  下游轮次: string
  重复请求?: boolean
  [field: string]: unknown
}

export type RoundRow = {
  id: number
  检查名称: string
  前置任务: string
  轮次: string
  调度周期: string
  运行时间: string
  补报时间: string
  结果: string
  [field: string]: unknown
}

export type TodoRow = {
  id: number
  凭证编号: string
  检查名称: string
  预定时刻: string
  前置任务: string
  采用轮次: string
  状态: string
  处理说明: string
  回写时间: string
  abnormal: boolean
  [field: string]: unknown
}

async function postJson(path: string, body: Record<string, unknown>): Promise<ActionResult> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error('接口请求失败')
  return await response.json()
}

export async function listRounds(checkName = ''): Promise<RoundRow[]> {
  const query = new URLSearchParams()
  if (checkName) query.set('检查名称', checkName)
  const response = await request(`/api/dependency/rounds?${query.toString()}`)
  if (!response.ok) throw new Error('前置轮次读取失败')
  return (await response.json()).items
}

export async function registerRound(payload: {
  检查名称: string
  前置任务: string
  轮次: string
  补报时间: string
  调度周期?: string
  运行时间?: string
  结果?: string
}): Promise<ActionResult> {
  return postJson('/api/dependency/rounds', payload)
}

export async function listVouchers(planTime = ''): Promise<VoucherRow[]> {
  const query = new URLSearchParams()
  if (planTime) query.set('预定时刻', planTime)
  const response = await request(`/api/dependency/vouchers?${query.toString()}`)
  if (!response.ok) throw new Error('启动凭证读取失败')
  return (await response.json()).items
}

export async function issueVoucher(payload: {
  检查名称: string
  预定时刻: string
  定时任务?: string
  当前时刻?: string
}): Promise<ActionResult> {
  return postJson('/api/dependency/vouchers', payload)
}

export async function evaluateVoucher(
  voucherId: number,
  currentTime = '',
): Promise<ActionResult> {
  return postJson(`/api/dependency/vouchers/${voucherId}/evaluate`, {
    当前时刻: currentTime || undefined,
  })
}

export async function listTodos(status = ''): Promise<TodoRow[]> {
  const query = new URLSearchParams()
  if (status) query.set('状态', status)
  const response = await request(`/api/dependency/todos?${query.toString()}`)
  if (!response.ok) throw new Error('依赖待办读取失败')
  return (await response.json()).items
}

export async function recomputeTodo(
  todoId: number,
  remark: string,
): Promise<ActionResult> {
  return postJson(`/api/dependency/todos/${todoId}/recompute`, { 说明: remark })
}

export async function runScheduledTask(payload: {
  任务名称: string
  预定时刻: string
  下次执行?: string
  当前时刻?: string
}): Promise<ActionResult> {
  return postJson('/api/schedule/run', payload)
}
