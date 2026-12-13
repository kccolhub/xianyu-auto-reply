import { useState, type FormEvent } from 'react'
import { initializeAdminPassword } from '@/api/auth'
import { ButtonLoading } from '@/components/common/Loading'

export function InitialAdminForm({ accessible, onComplete }: {
  accessible: boolean
  onComplete: (message: string) => void
}) {
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (saving) return
    if (password !== confirmation) {
      setError('两次输入的密码不一致')
      return
    }
    setError('')
    setSaving(true)
    try {
      const result = await initializeAdminPassword(password)
      if (result.success || result.code === 409) {
        onComplete(result.message || '管理员已初始化，请登录')
        return
      }
      setError(result.message || '设置密码失败')
    } catch {
      setError('无法提交密码，请检查本地端口转发')
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <h2 className="text-xl vben-card-title text-slate-900 dark:text-white">初始化管理员</h2>
      <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
        {accessible ? '为 admin 设置登录密码，长度为 16 至 128 个字符。' : '请通过本地端口转发打开管理页面。'}
      </p>
      {accessible && (
        <form className="mt-5 space-y-4" onSubmit={submit}>
          <label className="block space-y-1 text-sm">
            <span>密码</span>
            <input className="input-ios w-full" type="password" autoComplete="new-password" required
              minLength={16} maxLength={128} value={password} onChange={(event) => setPassword(event.target.value)} />
          </label>
          <label className="block space-y-1 text-sm">
            <span>确认密码</span>
            <input className="input-ios w-full" type="password" autoComplete="new-password" required
              value={confirmation} onChange={(event) => setConfirmation(event.target.value)} />
          </label>
          {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}
          <button type="submit" className="btn-ios-primary w-full" disabled={saving}>
            {saving ? <ButtonLoading /> : '保存密码'}
          </button>
        </form>
      )}
    </>
  )
}
