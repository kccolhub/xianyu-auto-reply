import { useEffect, useState } from 'react'
import { Loader2, Pencil, Plus, RefreshCw } from 'lucide-react'
import { createExternalSupplier, listExternalSuppliers, updateExternalSupplier, type ExternalSupplier } from '@/api/externalSuppliers'
import { PageLoading } from '@/components/common/Loading'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/apiError'

export function ExternalSuppliers() {
  const { addToast } = useUIStore()
  const [suppliers, setSuppliers] = useState<ExternalSupplier[]>([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [form, setForm] = useState<{ id?: number; name: string; endpoint: string; token: string; enabled: boolean; originalEndpoint?: string } | null>(null)

  async function load() {
    setLoading(true)
    try {
      setSuppliers(await listExternalSuppliers())
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '加载外部货源失败') })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void load() }, [])

  async function save(event: React.FormEvent) {
    event.preventDefault()
    if (!form || saving) return
    setSaving(true)
    try {
      const data = { name: form.name.trim(), endpoint: form.endpoint.trim(), token: form.token.trim() || undefined, enabled: form.enabled }
      if (form.id) await updateExternalSupplier(form.id, data)
      else await createExternalSupplier(data)
      setForm(null)
      addToast({ type: 'success', message: '货源已保存' })
      await load()
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '保存货源失败') })
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="p-4 space-y-4">
      <div className="flex flex-wrap justify-end gap-2">
        <button onClick={load} className="btn-ios-secondary"><RefreshCw className="w-4 h-4" />刷新</button>
        <button onClick={() => setForm({ name: '', endpoint: '', token: '', enabled: true })} className="btn-ios-primary">
          <Plus className="w-4 h-4" />新增外部货源
        </button>
      </div>
      {form && (
        <form onSubmit={save} className="border rounded-lg border-slate-200 dark:border-slate-700 p-4 space-y-4">
          <h2 className="font-medium">{form.id ? '编辑外部货源' : '新增外部货源'}</h2>
          <label className="input-label block">货源名称
            <input required maxLength={128} value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} className="input-ios" placeholder="Nodus" />
          </label>
          <label className="input-label block">取码接口地址
            <input required type="url" value={form.endpoint} onChange={e => setForm({ ...form, endpoint: e.target.value })} className="input-ios" placeholder="https://supplier.example.com/api/v1/fulfillments/allocate" />
          </label>
          <label className="input-label block">取码 Token
            <input required={!form.id || form.endpoint.trim() !== form.originalEndpoint} maxLength={2048} type="password" autoComplete="new-password" value={form.token} onChange={e => setForm({ ...form, token: e.target.value })} className="input-ios" placeholder={form.id && form.endpoint.trim() === form.originalEndpoint ? '留空沿用已配置的 Token' : '供货方签发的 Token'} />
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.enabled} onChange={e => setForm({ ...form, enabled: e.target.checked })} />启用货源
          </label>
          <div className="flex justify-end gap-2">
            <button type="button" disabled={saving} onClick={() => setForm(null)} className="btn-ios-secondary">取消</button>
            <button type="submit" disabled={saving} className="btn-ios-primary">{saving && <Loader2 className="w-4 h-4 animate-spin" />}保存</button>
          </div>
        </form>
      )}
      {loading ? <PageLoading /> : suppliers.length === 0 ? (
        <p className="text-center text-sm text-slate-500 py-10">暂无外部货源</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="table-ios">
            <thead><tr><th>货源名称</th><th>取码接口地址</th><th>Token</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>{suppliers.map(supplier => (
              <tr key={supplier.id}>
                <td>{supplier.name}</td>
                <td className="break-all">{supplier.endpoint}</td>
                <td>{supplier.token_configured ? '已配置' : '待配置'}</td>
                <td>{supplier.enabled ? '启用' : '停用'}</td>
                <td><button className="btn-ios-secondary" onClick={() => setForm({ id: supplier.id, name: supplier.name, endpoint: supplier.endpoint, originalEndpoint: supplier.endpoint, enabled: supplier.enabled, token: '' })}><Pencil className="w-4 h-4" />编辑</button></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
