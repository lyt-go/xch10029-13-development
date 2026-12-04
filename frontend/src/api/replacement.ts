/** 换机批次工作台专用接口封装：批次办理、受理表、读数归属判定与分账。 */
import { request } from './client'

export interface SwapLine {
  line_no: number
  line_id: string
  旧设备编号: string
  旧设备类型?: string
  新设备编号: string
  新设备类型?: string
  新机状态: string
  计划生效时间?: string
  行状态: string
  实际生效时间?: string
  受理明细ID?: number | null
  结果说明?: string
}

export interface ReplacementBatch {
  id: number
  status: string
  pending?: boolean
  abnormal?: boolean
  批次编号: string
  受理号: string
  批次类型: string
  测点编号: string
  测位名称: string
  关联隐患点: string
  办理人: string
  创建时间: string
  受理时间: string
  计划生效时间: string
  工作台状态: string
  中断时间?: string
  中断原因?: string
  恢复时间?: string
  备注说明?: string
  lines: SwapLine[]
  [key: string]: unknown
}

export interface Handover {
  id: number
  status: string
  受理号: string
  批次编号: string
  批次行号?: number
  对应组号?: string
  测点编号: string
  测位名称: string
  关联隐患点: string
  旧设备编号: string
  旧设备类型?: string
  新设备编号: string
  新设备类型?: string
  生效起始时间: string
  生效结束时间?: string
  确认时间?: string
  办理人?: string
  状态说明?: string
  备注说明?: string
}

export interface MeasurePoint {
  id: number
  status: string
  测点编号: string
  测位名称: string
  关联隐患点: string
  监测类型?: string
  位置描述?: string
  负责人?: string
  启用日期?: string
  备注说明?: string
  设备数?: number
  批次数?: number
  有效对应数?: number
  待办行?: Array<{ 批次: string; 行: string; 设备: string; 状态: string }>
  [key: string]: unknown
}

export interface LineResult {
  line_id: string
  旧设备编号: string
  新设备编号?: string
  outcome: 'success' | 'waiting' | 'conflict' | 'already_effective'
  message: string
  reason?: string
  reason_text?: string
  wait_for?: string
  handover_id?: number
  生效起始时间?: string
  winner?: {
    批次编号: string
    受理号: string
    旧设备编号: string
    新设备编号: string
    生效起始时间: string
    受理明细ID: number
  }
}

export interface ConfirmResult {
  ok: boolean
  message: string
  batch: ReplacementBatch
  results: LineResult[]
  completed: Handover[]
  waiting: LineResult[]
  conflicts: LineResult[]
  winner_refs: LineResult['winner'][]
  point_effective: Handover[]
  effective_time: string
  code?: string
}

export interface ResolveResult {
  ok: boolean
  测点编号: string
  测位名称: string
  判定时刻: string
  mappings: Array<{
    旧设备编号: string
    当时有效设备: string
    新设备编号: string
    生效起始时间: string
    批次编号: string
    受理号: string
    受理明细ID: number
  }>
  reported_device?: string
  valid_device?: string
  reported_device_valid?: boolean
  basis?: string
  account_hint?: string
  correspondence?: {
    受理号: string
    批次编号: string
    旧设备编号: string
    新设备编号: string
    生效起始时间: string
  } | null
  message?: string
  code?: string
}

export interface LedgerItem {
  id: number
  关联设备: string
  关联隐患点?: string
  测点编号?: string
  入账类别?: string
  水平位移?: string
  垂直位移?: string
  合位移?: string
  采集时间: string
  补录时间?: string
  数据质量?: string
  备注说明?: string
  有效性判定?: ResolveResult
  异常说明?: string
}

export interface LedgerResult {
  ok: boolean
  point: MeasurePoint
  accounts: {
    old_device_late: { 账册名称: string; 说明: string; count: number; 水平位移合计?: number; 垂直位移合计?: number; items: LedgerItem[] }
    new_device_collection: { 账册名称: string; 说明: string; count: number; 水平位移合计?: number; 垂直位移合计?: number; items: LedgerItem[] }
    old_device_normal: { 账册名称: string; 说明: string; count: number; items: LedgerItem[] }
    mismatched: { 账册名称: string; count: number; items: LedgerItem[] }
  }
  effective_correspondences: Handover[]
}

export interface PointDetail {
  ok: boolean
  point: MeasurePoint
  devices: Array<Record<string, unknown> & { 设备编号: string; 设备类型?: string; status: string }>
  batches: ReplacementBatch[]
  forms: Handover[]
  readings: LedgerItem[]
  effective_map: Handover[]
  timeline: Array<{ time?: string; type: string; text: string }>
}

export interface OverviewResult {
  ok: boolean
  points: number
  batches: number
  accepted: number
  completed_batches: number
  effective_correspondences: number
  interrupted_batches: string[]
  pending_lines: Array<{ batch: string; line: string; device: string; new_device: string; state: string; note: string }>
}

export interface CreateBatchPayload {
  批次编号?: string
  批次类型?: string
  测点编号?: string
  测位名称?: string
  关联隐患点?: string
  办理人?: string
  计划生效时间?: string
  备注说明?: string
  auto_accept?: boolean
  items: Array<{
    旧设备编号: string
    新设备编号?: string
    新机状态?: string
    计划生效时间?: string
    备注说明?: string
  }>
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  if (!response.ok) {
    let detail = `接口返回 ${response.status}`
    try {
      const body = await response.json()
      detail = body.detail || body.message || detail
    } catch {
      /* ignore */
    }
    throw new Error(detail)
  }
  return (await response.json()) as T
}

async function postJson<T>(path: string, body?: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = (await response.json().catch(() => ({}))) as T & { detail?: string }
  if (!response.ok) {
    throw new Error(data.detail || `接口返回 ${response.status}`)
  }
  return data
}

export const replacementApi = {
  overview: () => getJson<OverviewResult>('/api/replacement/overview'),
  listPoints: () => getJson<{ ok: boolean; items: MeasurePoint[]; total: number }>('/api/replacement/points'),
  pointDetail: (ref: string) => getJson<PointDetail>(`/api/replacement/points/${encodeURIComponent(ref)}`),
  pointForm: (ref: string) =>
    getJson<{ ok: boolean; form: Record<string, unknown> }>(`/api/replacement/points/${encodeURIComponent(ref)}/form`),
  listBatches: (params: Record<string, string> = {}) => {
    const query = new URLSearchParams(params).toString()
    return getJson<{ ok: boolean; items: ReplacementBatch[]; total: number }>(
      `/api/replacement/batches${query ? `?${query}` : ''}`,
    )
  },
  batchDetail: (ref: string) =>
    getJson<{ ok: boolean; batch: ReplacementBatch; forms: Handover[] }>(
      `/api/replacement/batches/${encodeURIComponent(ref)}`,
    ),
  createBatch: (payload: CreateBatchPayload) =>
    postJson<{ ok: boolean; replayed?: boolean; batch?: ReplacementBatch; message: string; code?: string }>(
      '/api/replacement/batches', payload,
    ),
  accept: (ref: string) => postJson<{ ok: boolean; batch: ReplacementBatch; message: string; code?: string }>(
    `/api/replacement/batches/${encodeURIComponent(ref)}/accept`, {}),
  interrupt: (ref: string, reason?: string) =>
    postJson<{ ok: boolean; batch?: ReplacementBatch; message: string; code?: string }>(
      `/api/replacement/batches/${encodeURIComponent(ref)}/interrupt`, { reason: reason ?? '' }),
  resume: (ref: string) =>
    postJson<{ ok: boolean; batch: ReplacementBatch; message: string; code?: string }>(
      `/api/replacement/batches/${encodeURIComponent(ref)}/resume`, {}),
  confirm: (ref: string, body: { effective_time?: string; line_ids?: string[]; remark?: string }) =>
    postJson<ConfirmResult>(`/api/replacement/batches/${encodeURIComponent(ref)}/confirm`, body),
  markReady: (ref: string, lineRef: string, ready: boolean, note?: string) =>
    postJson<{ ok: boolean; batch: ReplacementBatch; line: SwapLine; message: string; code?: string }>(
      `/api/replacement/batches/${encodeURIComponent(ref)}/lines/${encodeURIComponent(lineRef)}/readiness`,
      { ready, note: note ?? '' },
    ),
  listForms: (params: Record<string, string> = {}) => {
    const query = new URLSearchParams(params).toString()
    return getJson<{ ok: boolean; items: Handover[]; total: number }>(
      `/api/replacement/forms${query ? `?${query}` : ''}`,
    )
  },
  resolve: (params: Record<string, string>) => {
    const query = new URLSearchParams(params).toString()
    return getJson<ResolveResult>(`/api/replacement/resolve-device?${query}`)
  },
  ledger: (point: string) => getJson<LedgerResult>(`/api/replacement/ledger?point=${encodeURIComponent(point)}`),
  supplement: (payload: Record<string, string>) =>
    postJson<{ ok: boolean; reading: LedgerItem; attribution: ResolveResult; message: string; code?: string }>(
      '/api/replacement/supplement-reading', payload),
}
