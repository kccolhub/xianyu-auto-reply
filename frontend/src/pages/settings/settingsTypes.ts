import type { Dispatch, SetStateAction } from 'react'
import type { SystemSettings } from '@/types'

export type SettingsTab = 'basic' | 'security' | 'contact' | 'appearance' | 'payment' | 'agent' | 'user' | 'runtime'
export type SetSystemSettings = Dispatch<SetStateAction<SystemSettings | null>>
