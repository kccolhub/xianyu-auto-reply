import { get, post, put } from '@/utils/request'

export interface ExternalSupplier {
  id: number
  name: string
  endpoint: string
  enabled: boolean
  token_configured: boolean
}

export interface SupplierInput {
  name: string
  endpoint: string
  token?: string
  enabled: boolean
}

const prefix = '/api/v1/external-suppliers'
export const listExternalSuppliers = (): Promise<ExternalSupplier[]> => get(prefix)
export const createExternalSupplier = (data: SupplierInput): Promise<ExternalSupplier> => post(prefix, data)
export const updateExternalSupplier = (id: number, data: SupplierInput): Promise<ExternalSupplier> => put(`${prefix}/${id}`, data)
export const getExternalStock = (id: number, accountId: string, sku: string): Promise<{ sku: string; available: number }> =>
  get(`${prefix}/${id}/stock?${new URLSearchParams({ account_id: accountId, sku })}`)
