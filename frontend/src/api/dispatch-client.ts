/** 现场调度 API：清单下载、入口改期、门岗验放与现场状态。 */
import { request } from './client'
import type {
  AdmissionResult,
  DispatchManifest,
  DispatchSessionStatus,
  RescheduleResult,
} from '@/data/dispatch-types'

const DISPATCH_BASE = '/api/dispatch-center'

export async function fetchManifest(
  sessionNo: string,
  version?: string,
): Promise<DispatchManifest> {
  const query = version ? `?version=${encodeURIComponent(version)}` : ''
  const response = await request(`${DISPATCH_BASE}/session/${sessionNo}/manifest${query}`)
  if (!response.ok) throw new Error('现场调度清单读取失败')
  return await response.json()
}

export async function fetchSessionStatus(
  sessionNo: string,
  at?: string,
): Promise<DispatchSessionStatus> {
  const query = at ? `?at=${encodeURIComponent(at)}` : ''
  const response = await request(`${DISPATCH_BASE}/session/${sessionNo}/status${query}`)
  if (!response.ok) throw new Error('现场状态读取失败')
  return await response.json()
}

export async function rescheduleSession(
  sessionNo: string,
  openStart: string,
  operator = '布展负责人',
): Promise<RescheduleResult> {
  const response = await request(`${DISPATCH_BASE}/session/${sessionNo}/reschedule`, {
    method: 'POST',
    body: JSON.stringify({ open_start: openStart, operator }),
  })
  return await response.json()
}

export async function submitAdmission(payload: {
  session_no: string
  vehicle_no: string
  version?: string
  at?: string
  operator?: string
}): Promise<AdmissionResult> {
  const response = await request(`${DISPATCH_BASE}/admission`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function downloadManifest(sessionNo: string, version?: string): Promise<void> {
  const query = version ? `?version=${encodeURIComponent(version)}` : ''
  const response = await request(`${DISPATCH_BASE}/session/${sessionNo}/export${query}`)
  if (!response.ok) throw new Error('清单下载失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `dispatch-${sessionNo}-${version ?? 'current'}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}
