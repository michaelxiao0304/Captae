import type { ComponentProps, ReactNode } from 'react'
import { Field, FieldLabel } from '@ui-sdk/react/field'
import { GlassButton } from './components/liquid-glass'
import { GlassDialogContent } from './components/liquid-glass/glass-dialog'
import { GlassInput } from './components/liquid-glass/glass-input'
import { t } from '../i18n.js'

export function Button({ primary = false, className = '', ...props }: ComponentProps<typeof GlassButton> & { primary?: boolean }) {
  return <GlassButton size="lg" material="tinted" className={`${primary ? 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900' : 'bg-neutral-100 text-neutral-800 dark:bg-neutral-800 dark:text-neutral-100'} ${className}`} {...props} />
}
export function DialogContent({ className = '', ...props }: ComponentProps<typeof GlassDialogContent>) {
  return <GlassDialogContent tint={1} dim={0.42} className={`app-dialog ${className}`} {...props} />
}
export function TextField({ label, ...props }: ComponentProps<typeof GlassInput> & { label: string }) {
  return <Field className="form-field"><FieldLabel className="field-label">{label}</FieldLabel>
    <GlassInput size="lg" material="tinted" className="w-full bg-neutral-100 dark:bg-neutral-800" clearLabel={t('清空')} {...props} /></Field>
}
export function Panel({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{children}</section>
}
export function Header({ admin = false }: { admin?: boolean }) {
  return <header className="site-header"><a className="brand" href="/captae/">
    <img src="/captae/logo.png" alt="" width="36" height="36" /><span>{t('多媒体助手')}</span></a>
    <span className="header-caption">{admin ? t('控制台') : t('网页下载')}</span></header>
}
