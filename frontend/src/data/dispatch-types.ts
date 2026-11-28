/** 现场调度清单类型：门岗到场核销、布展窗口改期与放行回执。 */

export interface DispatchVehicle {
 车次编号: string
  车牌号: string
  展品名称: string
  预约时段: string
  可入场时刻: string
  入场状态: string
}

export interface DispatchManifest {
  ok: boolean
  场次编号: string
  场次名称: string
  入口: string
  展期: string
  布展窗口: string
  清单版本: string
  清单编号: string
  清单状态: string
  是否当前有效: boolean
  可入场运输单: string[]
  生成时刻: string
  车辆: DispatchVehicle[]
  vehicle_count: number
}

export interface DispatchReceipt {
  回执编号: string
  场次编号: string
  车次编号: string
  车牌号: string
  展品名称: string
  清单编号: string
  清单版本: string
  核销时刻: string
  操作人: string
  入场章: string
}

export interface ManifestBrief {
  清单编号: string
  清单版本: string
  清单状态: string
  布展窗口: string
  生成时刻: string
  是否当前有效: boolean
}

export interface CredentialRecord {
  车次编号: string
  车牌号: string
  展品名称: string
  预约时段: string
  可入场时刻: string
  凭据状态: string
  清单版本: string
  回执: DispatchReceipt | null
}

export interface DelayedVehicle {
  车次编号: string
  展品名称: string
  原预约时段: string
  推迟至: string
}

export interface DispatchSessionStatus {
  ok: boolean
  场次编号: string
  场次名称: string
  入口: string
  展期: string
  核销时刻: string
  当前版本: string
  当前清单编号: string
  当前布展窗口: string
  清单版本列表: ManifestBrief[]
  有效凭据: CredentialRecord[]
  推迟车次: DelayedVehicle[]
  全部车次: CredentialRecord[]
  此前入场章: DispatchReceipt[]
  统计: {
    清单车次: number
    有效凭据: number
    推迟车次: number
    已盖入场章: number
  }
}

export interface AdmissionResult {
  ok: boolean
  duplicate?: boolean
  message?: string
  reason?: string
  receipt?: DispatchReceipt
  counted?: number
  unique_count?: number
  superseded?: boolean
  current_version?: string
  wrong_session?: boolean
  not_listed?: boolean
  delayed?: boolean
  delayed_until?: string
  window_closed?: boolean
}

export interface RescheduleResult {
  ok: boolean
  reason: string
  session_no?: string
  previous_version?: string
  current_version?: string
  delayed_vehicles?: DispatchVehicle[]
  manifest?: DispatchManifest
}
