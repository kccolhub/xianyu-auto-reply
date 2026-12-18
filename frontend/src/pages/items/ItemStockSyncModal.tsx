import { useEffect, useState } from 'react'
import { Loader2, RefreshCw, X } from 'lucide-react'
import { getItemStockSync, saveItemStockSync, runItemStockSync, type ItemStockSyncConfig } from '@/api/items'
import type { Item } from '@/types'
import { useUIStore } from '@/store/uiStore'
import { getApiErrorMessage } from '@/utils/apiError'

interface Props {
  item: Item
  onClose: () => void
  onSynced: () => void
}

export default function ItemStockSyncModal({ item, onClose, onSynced }: Props) {
  const { addToast } = useUIStore()
  const [config, setConfig] = useState<ItemStockSyncConfig | null>(null)
  const [status, setStatus] = useState<ItemStockSyncConfig | null>(null)
  const [enabled, setEnabled] = useState(false)
  const [interval, setIntervalValue] = useState('600')
  const [maxStock, setMaxStock] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    async function refresh(initial: boolean) {
      try {
        const result = await getItemStockSync(item.cookie_id, item.item_id)
        if (cancelled) return
        setStatus(result)
        if (initial) {
          setConfig(result)
          setEnabled(result.enabled)
          setIntervalValue(String(result.interval_seconds))
          setMaxStock(result.max_stock === null ? '' : String(result.max_stock))
        }
      } catch (error) {
        if (initial && !cancelled) addToast({ type: 'error', message: getApiErrorMessage(error, '读取库存同步设置失败') })
      }
    }
    void refresh(true)
    const timer = window.setInterval(() => void refresh(false), 5000)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [item.cookie_id, item.item_id, addToast])

  async function save() {
    const seconds = Number(interval)
    const limit = maxStock.trim() ? Number(maxStock) : null
    if (!Number.isInteger(seconds) || seconds < 10 || seconds > 86400 || (limit !== null && (!Number.isInteger(limit) || limit < 1 || limit > 999999))) {
      addToast({ type: 'error', message: '间隔须为 10–86400 秒，最大库存须为 1–999999' })
      return
    }
    setBusy(true)
    try {
      const result = await saveItemStockSync(item.cookie_id, item.item_id, { enabled, interval_seconds: seconds, max_stock: limit })
      setConfig(result)
      setStatus(result)
      addToast({ type: 'success', message: '库存同步设置已保存' })
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '保存库存同步设置失败') })
    } finally {
      setBusy(false)
    }
  }

  async function syncNow() {
    setBusy(true)
    try {
      const result = await runItemStockSync(item.cookie_id, item.item_id)
      addToast({ type: result.success ? 'success' : 'error', message: result.message || '库存同步结束' })
      setStatus(await getItemStockSync(item.cookie_id, item.item_id))
      onSynced()
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '库存同步失败') })
    } finally {
      setBusy(false)
    }
  }

  const dirty = !config || enabled !== config.enabled || interval !== String(config.interval_seconds) || maxStock !== (config.max_stock === null ? '' : String(config.max_stock))
  const lastStatus = status?.last_status === 'success' ? '成功' : status?.last_status === 'failed' ? '失败' : status?.last_status === 'running' ? '同步中' : status?.last_status === 'queued' ? '等待同步' : '尚未同步'

  return (
    <div className="modal-overlay">
      <div className="modal-content max-w-lg">
        <div className="modal-header">
          <h2 className="modal-title">库存同步</h2>
          <button onClick={onClose} className="modal-close" disabled={busy}><X className="w-4 h-4" /></button>
        </div>
        <div className="modal-body space-y-4">
          <p className="font-medium">{item.item_title || item.title || item.item_id}</p>
          <label className="flex items-center gap-2"><input type="checkbox" checked={enabled} disabled={!config || busy} onChange={e => setEnabled(e.target.checked)} />自动库存同步</label>
          <label className="input-label block">同步间隔（秒）<input type="number" min={10} max={86400} step={1} className="input-ios" value={interval} disabled={!config || busy} onChange={e => setIntervalValue(e.target.value)} /></label>
          <p className="text-xs text-slate-500">默认 600 秒（10 分钟）。发货后自动校验一次。</p>
          <label className="input-label block">最大展示库存（可选）<input type="number" min={1} max={999999} step={1} className="input-ios" value={maxStock} placeholder="留空使用货源库存" disabled={!config || busy} onChange={e => setMaxStock(e.target.value)} /></label>
          <p className="text-xs text-slate-500">按商品关联的外部货源卡券匹配规格并同步库存，价格沿用闲鱼当前售价。</p>
          <div className="rounded-lg border border-slate-200 dark:border-slate-700 p-3 space-y-2">
            <p className="font-medium">最近同步：{lastStatus}</p>
            {status?.last_run_at && <p className="text-sm text-slate-500">{new Date(status.last_run_at).toLocaleString()}</p>}
            {status?.last_message && <p className="text-sm break-words">{status.last_message}</p>}
          </div>
        </div>
        <div className="modal-footer flex gap-2">
          <button className="btn-ios-secondary" onClick={onClose} disabled={busy}>关闭</button>
          <button className="btn-ios-secondary" onClick={syncNow} disabled={busy || dirty}><RefreshCw className="w-4 h-4" />立即同步</button>
          <button className="btn-ios-primary" onClick={save} disabled={busy || !config || !dirty}>{busy && <Loader2 className="w-4 h-4 animate-spin" />}保存</button>
        </div>
      </div>
    </div>
  )
}
