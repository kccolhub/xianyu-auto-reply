import { useEffect, useState } from 'react'
import { RefreshCw, X } from 'lucide-react'
import { getCardStockSync, queueCardStockSync, type CardData, type CardStockSyncItem } from '@/api/cards'
import { getApiErrorMessage } from '@/utils/apiError'
import { useUIStore } from '@/store/uiStore'

const labels: Record<string, string> = { queued: '等待同步', running: '同步中', success: '成功', failed: '失败' }

export function CardStockSyncModal({ card, onClose }: { card: CardData; onClose: () => void }) {
  const { addToast } = useUIStore()
  const [items, setItems] = useState<CardStockSyncItem[] | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    const refresh = async () => {
      try {
        const result = await getCardStockSync(card.id!)
        if (!cancelled) setItems(result.items)
      } catch (error) {
        if (!cancelled) addToast({ type: 'error', message: getApiErrorMessage(error, '读取关联商品同步状态失败') })
      }
    }
    void refresh()
    const timer = window.setInterval(() => void refresh(), 5000)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [card.id, addToast])

  async function run() {
    setBusy(true)
    try {
      const result = await queueCardStockSync(card.id!)
      setItems(result.items)
      addToast({ type: 'success', message: `已提交 ${result.scheduled} 个关联商品库存同步` })
    } catch (error) {
      addToast({ type: 'error', message: getApiErrorMessage(error, '提交库存同步失败') })
    } finally { setBusy(false) }
  }

  return <div className="modal-overlay">
    <div className="modal-content max-w-3xl">
      <div className="modal-header"><h2 className="modal-title">同步关联商品库存</h2><button onClick={onClose} className="modal-close"><X className="w-4 h-4" /></button></div>
      <div className="modal-body space-y-3">
        <p className="font-medium">{card.name}</p>
        <p className="text-sm text-slate-500">一次手动同步所有关联商品。每个商品按自己的卡券和库存配置执行。</p>
        {!items ? <p>加载中…</p> : items.length === 0 ? <p>暂无关联商品</p> : <div className="max-h-[50vh] overflow-y-auto space-y-2">
          {items.map(item => <div key={`${item.account_id}:${item.item_id}`} className="rounded border border-slate-200 dark:border-slate-700 p-3">
            <div className="flex justify-between gap-3"><span className="font-medium">{item.title}</span><span>{labels[item.last_status || ''] || '尚未同步'}</span></div>
            <div className="text-xs text-slate-500">{item.account_id} · {item.item_id}</div>
            {item.last_message && <p className="text-sm mt-1 break-words">{item.last_message}</p>}
          </div>)}
        </div>}
      </div>
      <div className="modal-footer"><button className="btn-ios-secondary" onClick={onClose}>关闭</button><button className="btn-ios-primary" disabled={busy || !items?.length} onClick={run}><RefreshCw className="w-4 h-4" />同步所有商品</button></div>
    </div>
  </div>
}
