import { useEffect, useState } from 'react'
import { RefreshCw, X } from 'lucide-react'
import { getExternalSupplierCatalog, type SupplierCatalogSKU } from '@/api/externalSuppliers'
import { getApiErrorMessage } from '@/utils/apiError'

export function SupplierCatalogModal({ supplierId, supplierName, onClose, onSelect }: {
  supplierId: number; supplierName: string; onClose: () => void; onSelect?: (sku: SupplierCatalogSKU) => void
}) {
  const [rows, setRows] = useState<SupplierCatalogSKU[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    let stop = false
    setLoading(true)
    setError('')
    getExternalSupplierCatalog(supplierId).then(result => {
      if (!stop) setRows(result.skus)
    }).catch(err => {
      if (!stop) setError(getApiErrorMessage(err, '加载货源目录失败'))
    }).finally(() => { if (!stop) setLoading(false) })
    return () => { stop = true }
  }, [supplierId, refresh])

  const query = search.trim().toLowerCase()
  const visible = rows.filter(row => [row.sku, row.sku_code, row.name, row.product_name].some(value => value?.toLowerCase().includes(query)))
  return <div className="modal-overlay" style={{ zIndex: 80 }}>
    <div className="modal-content max-w-4xl">
      <div className="modal-header"><h2 className="modal-title">{supplierName} · 货源目录</h2><button className="modal-close" onClick={onClose}><X className="w-4 h-4" /></button></div>
      <div className="modal-body space-y-3">
        <div className="flex gap-2"><input className="input-ios flex-grow" placeholder="搜索商品名称、SKU 编码或 ID" value={search} onChange={event => setSearch(event.target.value)} /><button className="btn-ios-secondary" disabled={loading} onClick={() => setRefresh(n => n + 1)}><RefreshCw className="w-4 h-4" />刷新</button></div>
        {loading ? <p>正在获取货源目录…</p> : error ? <p className="text-red-500">{error}</p> : !visible.length ? <p>暂无授权的 SKU</p> : <div className="max-h-[50vh] overflow-auto"><table className="table-ios"><thead><tr><th>商品 / 规格</th><th>SKU ID</th><th>SKU 编码</th><th>价格</th><th>可用库存</th><th>状态</th>{onSelect && <th>操作</th>}</tr></thead><tbody>
          {visible.map(row => <tr key={row.sku}><td><div className="font-medium">{row.product_name || row.name || row.sku}</div><div className="text-xs text-slate-500">{row.name || '—'}</div></td><td>{row.sku}</td><td>{row.sku_code || '—'}</td><td>{row.price || '—'}</td><td>{row.available}</td><td>{row.active ? '启用' : '停用'}</td>{onSelect && <td><button className="btn-ios-secondary" disabled={!row.active} onClick={() => onSelect(row)}>选择</button></td>}</tr>)}
        </tbody></table></div>}
        {!loading && !error && <p className="text-xs text-slate-500">共 {visible.length} / {rows.length} 个授权 SKU</p>}
      </div>
      <div className="modal-footer"><button className="btn-ios-secondary" onClick={onClose}>关闭</button></div>
    </div>
  </div>
}
