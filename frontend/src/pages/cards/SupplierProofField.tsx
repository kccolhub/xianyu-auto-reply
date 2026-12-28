import { useRef } from 'react'

const variables = [
  ['DELIVERY_CONTENT', '完整卡密', 'DEMO-1234'],
  ['MASKED_DELIVERY_CONTENT', '卡密尾号', '****1234'],
  ['order_id', '订单编号', '100001'],
  ['quantity', '发货数量', '1'],
  ['supplier_sku', '货源 SKU', 'SKU-01'],
  ['item_title', '商品标题', '示例礼品卡'],
  ['item_id', '商品编号', '200001'],
  ['buyer_name', '买家昵称', '示例买家'],
  ['buyer_id', '买家编号', '300001'],
  ['seller_name', '卖家名称', '示例店铺'],
]
const examples = new Map(variables.map(([name, , example]) => [name, example]))
const token = /\{([A-Za-z_]+)\}/g

export function validProofTemplate(value: string) {
  return !/[{}]/.test(value.replace(token, (raw, name) => examples.has(name) ? '' : raw))
}

interface Props {
  value: string
  onChange: (value: string) => void
}

export function SupplierProofField({ value, onChange }: Props) {
  const input = useRef<HTMLTextAreaElement>(null)
  const insert = (name: string) => {
    const field = input.current
    if (!field) return
    const { selectionStart, selectionEnd } = field
    const text = '{' + name + '}'
    onChange(value.slice(0, selectionStart) + text + value.slice(selectionEnd))
    requestAnimationFrame(() => {
      field.focus()
      const pos = selectionStart + text.length
      field.setSelectionRange(pos, pos)
    })
  }
  return (
    <div className="space-y-2">
      <label className="input-label" htmlFor="supplier-proof">无需邮寄发货凭证（选填）</label>
      <textarea
        ref={input}
        id="supplier-proof"
        className="input-ios"
        rows={3}
        value={value}
        onChange={event => onChange(event.target.value)}
        placeholder="订单 {order_id} 已通过聊天发送 {quantity} 张卡密，请查收。"
      />
      <p className="text-xs text-gray-500">
        留空不填凭证。卡密仍通过聊天发送，收到成功回执后自动确认发货时填写。只发卡券或拼团免拼时不填。
      </p>
      <div className="flex flex-wrap gap-1.5">
        {variables.map(([name, label]) => (
          <button key={name} type="button" title={'{' + name + '}'} onClick={() => insert(name)}
            className="rounded-md bg-gray-100 px-2 py-1 text-xs text-gray-700 hover:text-blue-600 dark:bg-gray-800 dark:text-gray-200">
            {label}
          </button>
        ))}
      </div>
      <p className="text-xs text-gray-500">点击插入变量。{'{DELIVERY_CONTENT}'} 代表完整卡密，多张按行排列。</p>
      {value.includes('{DELIVERY_CONTENT}') && (
        <p className="text-xs text-amber-600 dark:text-amber-400">完整卡密也会提交到闲鱼凭证。只想展示末四位可改用「卡密尾号」。</p>
      )}
      {!validProofTemplate(value) ? (
        <p role="alert" className="text-xs text-red-500">请检查变量名称和花括号，或使用上方按钮插入。</p>
      ) : value.trim() && (
        <div className="rounded-lg bg-gray-50 p-3 text-sm dark:bg-gray-800">
          <p className="mb-1 text-xs text-gray-500">凭证预览（示例数据）</p>
          <p className="whitespace-pre-wrap break-all">{value.trim().replace(token, (_, name) => examples.get(name) || '')}</p>
        </div>
      )}
    </div>
  )
}
